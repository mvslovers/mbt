"""mbt v2 distribution builder -- assemble the SMP4 installation package.

Reads the `[distribution]` table of project.toml and writes two release
assets into dist/:

    <product>-<version>-dist.zip     README + every XMIT + the jobs
    <product>-<version>-dist.tar.gz  the same, for people without unzip

Their contents -- the source-library XMITs and the generated jobs -- are
built under <builddir>/dist-stage/ and published only inside the archives.
They are of no use on their own: a job that installs a SYSMOD belongs with
the SYSMOD it installs. What stays a separate asset is what stands on its
own, namely the load library XMIT (the modules without SMP) and the library
tarball that consumers resolve through `make deps`.

The load library XMIT is built by `make package` (ld370 --pack) before this
runs; this script picks it up and adds the source libraries alongside it.

Two transports, on purpose.  The load modules go through SMP, which is what
inventory, PTFs and RESTORE are for.  Sample material -- procedures, PARMLIB
patterns, jobs -- travels as its own XMIT built by xmit370 and is restored by
TSO RECEIVE, so its content answers to nothing but itself.

Everything here is offline: no MVS is touched, which is what lets it run in
the release CI.

Usage:
    python3 mbtdist.py [--project project.toml] [--distdir dist]
"""

import argparse
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from mbt import EXIT_CONFIG, EXIT_SUCCESS
from mbt import distribution as D
from mbt.buildstamp import _git
from mbt.jcl import render_template
from mbt.version import to_vrm

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover -- Python < 3.11
    import tomli as tomllib


def _log(msg: str) -> None:
    print(f"[mbt] {msg}")


def _fail(msg: str) -> None:
    print(f"[mbt] ERROR: {msg}", file=sys.stderr)
    sys.exit(EXIT_CONFIG)


def _stats_date() -> str | None:
    """The commit date, so a release artifact is byte-reproducible.

    Without it xmit370 takes the ISPF statistics from each file's mtime, and
    two builds of the same commit produce different XMITs.  The commit date is
    both stable and honest -- unlike a fixed constant, it still says something
    true about the members.  Outside a git checkout there is nothing to use
    and the statistics fall back to mtime.
    """
    return _git("log", "-1", "--format=%cd", "--date=format:%Y-%m-%d")


def _stage_library(lib: D.Library, subst: dict[str, str],
                   stage_root: Path) -> Path:
    """Copy a library directory, substituting placeholders, ready to pack.

    The repo keeps `@LINKLIB@` in a procedure's STEPLIB rather than a real
    dataset name, because the name depends on the version being built.  The
    substitution therefore cannot happen in place -- it happens here, into a
    staging copy xmit370 then packs.

    Sub-directories and dot-files are skipped, which is also what xmit370
    does, so the two never disagree about what a library contains.
    """
    src = Path(lib.dir)
    if not src.is_dir():
        raise D.DistributionError(
            f"[[distribution.library]] dir = '{lib.dir}' is not a directory"
        )
    dest = stage_root / lib.target_dd.lower()
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)

    count = 0
    for path in sorted(src.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        D.member_name(path)           # fail early on an unusable member name
        text = path.read_text(encoding="utf-8")
        for placeholder, value in subst.items():
            text = text.replace(placeholder, value)
        (dest / path.name).write_text(text, encoding="utf-8")
        count += 1
    if not count:
        raise D.DistributionError(
            f"[[distribution.library]] dir = '{lib.dir}' contains no members"
        )
    return dest


def _pack_library(staged: Path, target_dsn: str, out_file: Path,
                  stats_date: str | None) -> None:
    """Pack a staged directory into an XMIT with xmit370.

    xmit370 does its own validation and refuses anything that would not
    survive the trip -- a line longer than the LRECL, a tab, a byte with no
    EBCDIC mapping -- naming file, line and column.  That is the right place
    for those checks: they belong to the transport, not to the SYSMOD.
    """
    cmd = ["xmit370", "create", "-o", str(out_file), "--dsn", target_dsn]
    if stats_date:
        cmd += ["--stats-date", stats_date]
    cmd.append(str(staged))
    try:
        r = subprocess.run(cmd, capture_output=True, text=True)
    except FileNotFoundError:
        raise D.DistributionError(
            "xmit370 not found on PATH. It is part of the cc370 toolchain "
            "(make -C cc370 install); the release CI already installs it."
        )
    if r.returncode != 0:
        raise D.DistributionError(
            f"xmit370 failed for {staged} (rc={r.returncode}):\n"
            f"{r.stderr.strip() or r.stdout.strip()}"
        )


def build(project_file: str, distdir: str, builddir: str) -> int:
    with open(project_file, "rb") as f:
        cfg = tomllib.load(f)

    project = cfg.get("project", {})
    name = project.get("name", "unknown")
    version = project.get("version", "0.0.0")
    vrm = to_vrm(version)

    dist = D.parse(cfg, vrm)
    if dist is None:
        _log("No [distribution] section in project.toml -- nothing to build")
        return EXIT_SUCCESS

    modules = [m["name"] for m in cfg.get("module", [])]
    if not modules:
        raise D.DistributionError(
            "[distribution] needs at least one [[module]] to ship"
        )

    prefix = f"{name}-{version}"
    alloc_job = f"{prefix}-alloc.jcl"
    inst_job = f"{prefix}-inst.jcl"
    accept_job = f"{prefix}-accept.jcl"
    load_xmit = f"{prefix}-load.xmit"

    out = Path(distdir)
    out.mkdir(parents=True, exist_ok=True)

    # Everything that is only meaningful inside the archive is built here and
    # never lands in dist/ -- a release listing a job that installs a SYSMOD
    # next to the SYSMOD's own archive just invites downloading the wrong one.
    stage = Path(builddir) / "dist-stage"
    stage.mkdir(parents=True, exist_ok=True)

    if not (out / load_xmit).is_file():
        # package builds it immediately before this step; without it the
        # archive would ship an install job with nothing to install.
        raise D.DistributionError(
            f"{out / load_xmit} not found -- the load library XMIT is built "
            f"by 'make package' and must exist before the package is assembled"
        )

    # ---- the shipped source libraries ----
    # A member may use these rather than hard-code a dataset name that depends
    # on the version being built -- a procedure's STEPLIB above all.
    subst = {
        "@LINKLIB@": dist.smp.target,
        "@VRM@": vrm,
        "@VERSION@": version,
        "@FMID@": dist.smp.fmid,
    }
    for lib in dist.libraries:
        subst[f"@{lib.target_dd}@"] = lib.target

    stats_date = _stats_date()
    src_root = stage / "src"
    xmit_files = {dist.smp.lklib: load_xmit}
    for lib in dist.libraries:
        fname = f"{prefix}-{lib.target_dd.lower()}.xmit"
        staged = _stage_library(lib, subst, src_root)
        _pack_library(staged, lib.target, stage / fname, stats_date)
        xmit_files[lib.target] = fname
        _log(f"Packaged {fname} ({lib.dir} -> {lib.target})")
    shutil.rmtree(src_root, ignore_errors=True)

    # ---- the SYSMOD and the jobs ----
    aliases = {m["name"]: m["aliases"]
               for m in cfg.get("module", []) if m.get("aliases")}
    mcs = D.assemble_mcs(dist, modules, name, version, aliases)
    plan = D.receive_plan(dist, xmit_files)
    # the steps before the RECV that every SMP step names (pre_recv_gates)
    before = D.pre_recv_gates(plan[-1][0])

    alloc_jcl = render_template("smpalloc.jcl.tpl", {
        "JOBCARD": D.jobcard(D.job_name(name, "ALC"), f"{name.upper()[:12]} ALLOC"),
        "PRODUCT": name,
        "VERSION": version,
        "FMID": dist.smp.fmid,
        "INSTALL_JOB": inst_job,
        "ALLOC_DDS": D.render_alloc_dds(dist),
        "CHECK_CARDS": D.render_catalog_check(dist),
        "TGTVOL": dist.smp.target_volume,
        "DLBVOL": dist.smp.dlib_volume,
    })

    receive_summary = ["//*   DELOLD    make the RECEIVE targets absent"]
    for step, dsn, _ph, fname in plan:
        receive_summary.append(f"//*   {step:<9} {fname}")
        receive_summary.append(f"//*               -> {dsn}")
    cleanup_note = ("//*   CLEANUP   scratch the staging library, now spent")

    # With accept_fmid the install job ends after the APPLY: ACCEPT is the
    # point without a way back, so it is a job of its own that the user
    # submits (accept_jcl), and it takes the CLEANUP with it, since SMP reads
    # the staging library again at the ACCEPT.
    accept_jcl = ""
    if dist.smp.accept_fmid:
        accept_summary = ("//*   (ACCEPT and CLEANUP are a job of their own, "
                          "see the end)")
        accept_step = D.render_install_end(dist, accept_job)
        cleanup_step = "//"
        accept_jcl = render_template("smpaccept.jcl.tpl", {
            "JOBCARD": D.jobcard(D.job_name(name, "ACC"),
                                 f"{name.upper()[:12]} ACCEPT"),
            "PRODUCT": name,
            "VERSION": version,
            "FMID": dist.smp.fmid,
            "INSTALL_JOB": inst_job,
            "STAGING": "library",
            "BYPASS_NOTE": D.bypass_note(dist),
            "RESTORE_TEXT": D.accept_restore_text(dist),
            "GUARD_STEP": D.render_guard_step(dist),
            "ACCEPT_STEP": D.render_accept_step(dist),
            "CLEANUP_STEP": D.render_cleanup_step(dist, "ACCEPT.HMASMP"),
        })
    else:
        accept_summary = ("//*   (no ACCEPT -- this level never becomes the "
                          "restore base)\n" + cleanup_note)
        accept_step = "//*"
        cleanup_step = D.render_cleanup_step(
            dist, "APPLY.HMASMP",
            (D.APPLYCHK_GATE, D.RECV_GATE, *reversed(before)))

    inst_jcl = render_template("smpinst.jcl.tpl", {
        "JOBCARD": D.jobcard(D.job_name(name, "INS"), f"{name.upper()[:12]} INSTALL"),
        "PRODUCT": name,
        "VERSION": version,
        "FMID": dist.smp.fmid,
        "ALLOC_JOB": alloc_job,
        "EDIT_PREFIX": D.XMIT_EDIT_PREFIX,
        "LKLIB": dist.smp.lklib,
        "RECEIVE_SYSMOD": (
            f"//RECV    EXEC SMPREC,COND=(0,NE,{plan[-1][0]})\n"
            f"//SMPPTFIN DD  DATA,DLM={D.INSTREAM_DELIMITER}\n"
            f"{mcs.rstrip(chr(10))}\n{D.INSTREAM_DELIMITER}"),
        "RECEIVE_SUMMARY": "\n".join(receive_summary),
        "RECEIVE_STEPS": D.render_receive_steps(plan),
        "APPLY_DDS": D.render_apply_dds(dist),
        "RECV_DDS": "",
        "SMP_SCOPE": (
            "//* SMP handles the load modules only. The sample library is a plain\n"
            "//* PDS restored by TSO RECEIVE and is none of SMP's business: the\n"
            "//* product owns those patterns, the site owns the copies it makes of\n"
            "//* them. See the README for which member goes where."),
        "APPLY_WHAT": "copy the load modules into the target library",
        "APPLYCHK_EXEC": D.cond_card("//APPLYCHK EXEC SMPAPP,COND=",
                                     (*before, D.RECV_GATE)),
        "APPLY_EXEC": D.cond_card("//APPLY   EXEC SMPAPP,COND=",
                                  (*before, D.RECV_GATE, D.APPLYCHK_GATE)),
        "CHECK_RC": "RC=0",
        "ACCEPT_SUMMARY": accept_summary,
        "ACCEPT_STEP": accept_step,
        "CLEANUP_STEP": cleanup_step,
        "NO_RESTORE_NOTE": D.no_restore_note(dist),
        "RERUN_NOTE": D.rerun_note(dist),
    })

    # The jobs are uploaded to an FB/80 dataset and submitted, so they are held
    # to the same card discipline as the SYSMOD they carry. Checking the
    # rendered text rather than the templates is what catches a comment line
    # that only overflows once a long product name lands in it.
    D.check_card_text(alloc_jcl, alloc_job)
    D.check_card_text(inst_jcl, inst_job)

    (stage / alloc_job).write_text(alloc_jcl, encoding="utf-8")
    (stage / inst_job).write_text(inst_jcl, encoding="utf-8")
    jobs = f"{alloc_job} and {inst_job}"
    if accept_jcl:
        D.check_card_text(accept_jcl, accept_job)
        (stage / accept_job).write_text(accept_jcl, encoding="utf-8")
        jobs = f"{alloc_job}, {inst_job} and {accept_job}"
    _log(f"Generated {jobs} (FMID {dist.smp.fmid}) in {stage}/")

    # ---- archive ----
    payload: list[tuple[str, Path]] = []
    if dist.readme:
        readme = Path(dist.readme)
        if not readme.is_file():
            raise D.DistributionError(
                f"[distribution] readme = '{dist.readme}' does not exist"
            )
        payload.append(("README.md", readme))
    payload.append((load_xmit, out / load_xmit))
    for _step, dsn, _ph, fname in plan:
        if dsn != dist.smp.lklib:
            payload.append((fname, stage / fname))
    payload.append((alloc_job, stage / alloc_job))
    payload.append((inst_job, stage / inst_job))
    if accept_jcl:
        payload.append((accept_job, stage / accept_job))
    for item in dist.extra:
        p = Path(item)
        if not p.is_file():
            raise D.DistributionError(
                f"[distribution] extra = '{item}' does not exist"
            )
        payload.append((p.name, p))

    zip_path = out / f"{prefix}-dist.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for arcname, src in payload:
            z.write(src, f"{prefix}/{arcname}")

    tar_path = out / f"{prefix}-dist.tar.gz"
    with tarfile.open(tar_path, "w:gz") as t:
        for arcname, src in payload:
            t.add(src, f"{prefix}/{arcname}")

    _log(f"Packaged {zip_path.name} and {tar_path.name} "
         f"({len(payload)} files)")
    return EXIT_SUCCESS


def main() -> None:
    parser = argparse.ArgumentParser(
        description="mbt v2 SMP4 distribution builder")
    parser.add_argument("--project", default="project.toml")
    parser.add_argument("--distdir", default="dist")
    parser.add_argument("--builddir", default="build")
    args = parser.parse_args()

    if not os.path.exists(args.project):
        _fail(f"{args.project} not found")

    try:
        sys.exit(build(args.project, args.distdir, args.builddir))
    except D.DistributionError as e:
        _fail(str(e))
    except ValueError as e:
        _fail(str(e))


if __name__ == "__main__":
    main()

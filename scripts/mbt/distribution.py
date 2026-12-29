"""SMP4 distribution descriptor -- parse, validate, assemble the SYSMOD.

Turns the `[distribution]` table of a project.toml into the text artifacts an
operator needs to install the product on MVS 3.8j through SMP **Release 4**
(GC28-0673-6) -- not SMP/E: there are no CSI zones, no DDDEFs and no data
element type here.

The delivery model, measured on a live system in the `smptest` prototype:

    ld370 binds on the host, SMP copies on MVS.

`++MOD(x) LKLIB(dd)` combined with a **COPY** style `++JCLIN` (an IEBCOPY step,
not a link-edit step) makes SMP copy the finished load module instead of
re-binding it, so AC, RENT/REUS and the entry point survive exactly as ld370
set them.  Text members (PROC, PARMLIB, sample JCL) travel as `++MAC` steered
by `DISTLIB()`/`SYSLIB()`.

A release replaces the one before it through `++VER … DELETE(<old-fmid>)`
(`[distribution.smp] delete`).  SMP keys element ownership on `MOD(name)` in
the CDS, not on the library the element lives in, so a SYSMOD that does not
own an element cannot install it: the element summary says `NOT SEL`, nothing
is copied, and every condition code still reads success.  `DELETE` is how
ownership moves -- SMP deletes the predecessor's LMODs from the target
library, then copies the new ones in -- and it is why each release wants its
own FMID rather than re-spending one.  Measured on mvsdev 2026-09-14,
HMASMP LVL 04.48.

Everything in this module is pure: it takes parsed TOML plus file contents and
returns strings.  File, archive and template handling lives in mbtdist.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .datasets import mvs_qualifier


class DistributionError(Exception):
    """A `[distribution]` block is malformed or would generate invalid MCS."""


# --------------------------------------------------------------------------
# Hard limits.  Every one of these was a day lost in the smptest prototype;
# see SMP-COOKBOOK.md section 6.  They are checked, not documented and hoped for.
# --------------------------------------------------------------------------

#: An MCS statement is read to column 72; 73-80 is the sequence field.  A
#: statement whose terminating '.' falls past the limit is silently swallowed
#: and SMP reads the *next* statement as a continuation of this one.
#:
#: Measured, not assumed: job SMPXINL on mvsdev (SMP 4 level 04.48) received a
#: SYSMOD whose ++VER terminator sat in column 72 with RC 0, and the stored PTS
#: member came back byte-identical.  The smptest cookbook records this limit as
#: 71 -- one column too strict, and strict enough to reject its own committed
#: smp/TSMP100.mcs, whose line 6 is 72 columns and was received successfully.
MAX_MCS_COL = 72

#: A JCL statement, by contrast, is read to column 71 -- 72 is JCL's
#: continuation column.  This is the limit for the JCLIN cards inside a SYSMOD
#: and for the jobs we generate, so everything we emit is held to it.
MAX_CARD_COL = 71

#: F9 -- SMPAPP/SMPREC already define SMPTLIB themselves (the RELFILE work
#: volume).  Reusing it for our staging library collides without a diagnostic.
RESERVED_DDNAMES = frozenset({"SMPTLIB"})

#: F3 -- a longer programmer name on the JOB card is IEF642I EXCESSIVE
#: PARAMETER LENGTH and the job never runs.
MAX_PROGRAMMER_NAME = 20

#: The DDs of the HMASMP step of the SMPAPP procedure, in the order the
#: procedure lists them (HMASMP LVL 04.48; the library DDs all point at
#: SYS1.*), for the two systems we install on.  A DD of ours whose name is in
#: the procedure is an **override**.  JCL wants the overrides in the
#: procedure's order and ahead of every added DD; an override out of sequence
#: is not an override but a second DD of the same name: both datasets get
#: allocated, SMP uses the procedure's, and every message still reports the
#: ddname we wanted -- the mistake is not visible in the log (F1/T9).  SMPREC
#: carries no library DDs, so the RECEIVE step has nothing to override.
#:
#: The two procedures differ: the MVS/CE one also lists the A* and AOS*
#: distribution libraries (ASAMPLIB among them) and UMODLIB/UMODOBJ, the TK5
#: one does not.  ASAMPLIB is an override ahead of LINKLIB on MVS/CE and an
#: addition after SAMPLIB on TK5, so for a descriptor that uses both names no
#: single order serves both systems.
SMPAPP_PROCEDURES = {
    "mvsce": (
        "SYSUT1", "SYSUT2", "SYSUT3", "SYSUT4", "SYSPRINT", "ASMPRINT",
        "CMPPRINT", "COPPRINT", "LKDPRINT", "E37PRINT", "UPDPRINT",
        "ZAPPRINT", "SMPOUT", "SMPLOG", "SMPTLIB", "SYSLIB", "SMPACDS",
        "SMPACRQ", "SMPCDS", "SMPCRQ", "SMPMTS", "SMPPTS", "SMPSTS",
        "SMPSCDS", "SMPWRK1", "SMPWRK2", "SMPWRK3", "SMPWRK4", "SMPWRK5",
        "ACMDLIB", "AGENLIB", "AHELP", "AIMAGE", "ALPALIB", "AMACLIB",
        "AMODGEN", "AOS00", "AOS03", "AOS04", "AOS05", "AOS06", "AOS07",
        "AOS11", "AOS12", "AOS20", "AOS21", "AOS24", "AOS26", "AOS29",
        "AOS32", "AOSA0", "AOSA1", "AOSB0", "AOSB3", "AOSBN", "AOSC2",
        "AOSC5", "AOSC6", "AOSCA", "AOSCD", "AOSCE", "AOSD0", "AOSD7",
        "AOSD8", "AOSG0", "AOSH1", "AOSH3", "AOST3", "AOST4", "AOSU0",
        "APARMLIB", "APROCLIB", "ASAMPLIB", "ATCAMMAC", "ATSOMAC", "AUADS",
        "HASPSRC", "CMDLIB", "HELP", "IMAGELIB", "IMAGE", "LPALIB",
        "LINKLIB", "NUCLEUS", "MACLIB", "PARMLIB", "PROCLIB", "SAMPLIB",
        "SVCLIB", "TCOMMAC", "TELCMLIB", "UADS", "UMODLIB", "UMODOBJ",
        "VTAMLIB",
    ),
    "tk5": (
        "SYSUT1", "SYSUT2", "SYSUT3", "SYSUT4", "SYSPRINT", "ASMPRINT",
        "CMPPRINT", "COPPRINT", "LKDPRINT", "E37PRINT", "UPDPRINT",
        "ZAPPRINT", "SMPOUT", "SMPLOG", "SMPTLIB", "SYSLIB", "SMPACDS",
        "SMPACRQ", "SMPCDS", "SMPCRQ", "SMPMTS", "SMPPTS", "SMPSTS",
        "SMPSCDS", "SMPWRK1", "SMPWRK2", "SMPWRK3", "SMPWRK4", "SMPWRK5",
        "CMDLIB", "HASPSRC", "HELP", "IMAGELIB", "IMAGE", "LPALIB",
        "LINKLIB", "NUCLEUS", "MACLIB", "PARMLIB", "PROCLIB", "SAMPLIB",
        "SVCLIB", "TCOMMAC", "TELCMLIB", "UADS", "VTAMLIB",
    ),
}

#: The single step of both SMP procedures; DD overrides must carry it as a
#: qualifier, and so must a COND referback (F4: an unqualified one is IEF645I).
SMP_PROC_STEP = "HMASMP"

#: Terminator for the //SMPPTFIN DD DATA stream carrying the SYSMOD.
#:
#: The SYSMOD cannot ride a plain `DD *`: its JCLIN is JCL card images
#: starting with '//' in column 1, and any shipped procedure member is too;
#: the inline copy statements end on '/*' cards.  Each of those would cut the
#: stream short.  `DD DATA,DLM=` moves the terminator somewhere the payload
#: never goes -- provided no card in the payload starts with it, which
#: assemble_mcs() verifies rather than assumes.
INSTREAM_DELIMITER = "@@"

_FMID_RE = re.compile(r"^[A-Z][A-Z0-9]{6}$")
_DDNAME_RE = re.compile(r"^[A-Z@#$][A-Z0-9@#$]{0,7}$")
_QUALIFIER_RE = re.compile(r"^[A-Z@#$][A-Z0-9@#$-]{0,7}$")
_MEMBER_RE = re.compile(r"^[A-Z@#$][A-Z0-9@#$]{0,7}$")

_MAX_DSN = 44


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def ddname_of(dsn: str) -> str:
    """The DD name SMP uses for a dataset: its last qualifier.

    Not a convention we invented -- it is how SMP finds the library, and the
    manual states it for target libraries ("the ddnames used for target
    libraries are usually the lowest level qualifiers of the data set names,
    that is, TCAMLIB for SYS1.TCAMLIB") as well as for DLIBs.  The copy step
    rules extend it to the INDD/OUTDD names inside the JCLIN, warning that
    otherwise "SMP will generate incorrect DLIB and SYSLIB names".

    Making it the *only* rule is why the schema names datasets everywhere and
    never a bare ddname.
    """
    return dsn.split(".")[-1]


def member_name(path: str | Path) -> str:
    """Derive an MVS member name from a host file name.

    Same rule xmit370 uses when it packs a directory: the base name with one
    trailing extension removed, upper-cased.  `samplib/ufsdprm0` -> UFSDPRM0,
    `jcl/alloc.jcl` -> ALLOC.
    """
    name = Path(path).stem.upper()
    if not _MEMBER_RE.match(name):
        raise DistributionError(
            f"{path}: '{name}' is not a valid MVS member name "
            f"(1-8 of A-Z 0-9 @ # $, first character not a digit). "
            f"Rename the file."
        )
    return name


def check_dsn(dsn: str, what: str) -> str:
    """Validate a dataset name and the ddname that follows from it."""
    if not dsn:
        raise DistributionError(f"{what}: dataset name is empty")
    if len(dsn) > _MAX_DSN:
        raise DistributionError(
            f"{what}: '{dsn}' is {len(dsn)} characters, the MVS limit is {_MAX_DSN}"
        )
    for qual in dsn.split("."):
        if not _QUALIFIER_RE.match(qual):
            raise DistributionError(
                f"{what}: '{dsn}' has an invalid qualifier '{qual}' "
                f"(1-8 of A-Z 0-9 @ # $, first character not a digit)"
            )
    dd = ddname_of(dsn)
    if not _DDNAME_RE.match(dd):
        raise DistributionError(
            f"{what}: '{dsn}' yields the ddname '{dd}', which is not valid. "
            f"SMP addresses the library by the last qualifier, so it must be "
            f"a usable ddname."
        )
    if dd in RESERVED_DDNAMES:
        raise DistributionError(
            f"{what}: '{dsn}' yields the ddname '{dd}', which the SMPAPP and "
            f"SMPREC procedures already define themselves. The collision would "
            f"be silent -- choose a different last qualifier."
        )
    return dsn


def check_card_text(text: str, what: str) -> None:
    """Reject anything that will not survive an 80-column EBCDIC card deck.

    Three separate failure modes, all of them silent on MVS if they get
    through:

    * past column 71 -- for an MCS statement the '.' terminator falls off the
      card (F2).  Element bodies are held to the same limit: whether SMP4
      copies inline element data beyond column 71 is not established, and a
      wrong guess corrupts a member rather than failing a job.
    * a tab -- expands differently in every transfer path.
    * a byte outside ASCII -- the ASCII->EBCDIC conversion of an upload has no
      mapping for it. A UTF-8 em dash sneaking into samplib is exactly what
      ufsd commit b61fb69 had to clean up.
    """
    for n, line in enumerate(text.splitlines(), 1):
        if "\t" in line:
            raise DistributionError(
                f"{what}: line {n} contains a tab. Expand it -- tabs do not "
                f"survive the transfer to an 80-column card deck."
            )
        for ch in line:
            if not (0x20 <= ord(ch) <= 0x7E):
                raise DistributionError(
                    f"{what}: line {n} contains the non-ASCII or control "
                    f"character {ch!r} (U+{ord(ch):04X}). It has no EBCDIC "
                    f"mapping; use plain ASCII."
                )
        if len(line.rstrip()) > MAX_CARD_COL:
            raise DistributionError(
                f"{what}: line {n} reaches column {len(line.rstrip())}, past "
                f"{MAX_CARD_COL}:\n    {line}\n"
                f"An MCS card is only read to column {MAX_CARD_COL}."
            )


# --------------------------------------------------------------------------
# The descriptor
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Library:
    """One host directory shipped as its own XMIT, outside SMP.

    Sample material -- a started task procedure, a PARMLIB pattern, a format
    job -- travels as a source PDS built by xmit370 and unpacked by TSO
    RECEIVE, not as `++MAC` elements inside the SYSMOD.

    Two reasons.  The content stays free: an MCS card ends at column 72, so
    routing samples through the SYSMOD would make a *configuration pattern*
    answer to a delivery mechanism (ufsd's UFSDPRM0 had three MOUNT statements
    at 76 columns).  And SMP tracking buys nothing here, because the target
    datasets are versioned: every release lands in its own SAMPLIB, so there
    is no in-place update for an inventory to manage.

    What SMP still owns is the load modules -- which is what PTFs replace and
    what RESTORE needs.
    """

    dir: str
    target: str      # DSN the XMIT is received into

    @property
    def target_dd(self) -> str:
        return ddname_of(self.target)


#: The volumes of an MVS/CE system, used when the descriptor names none.  TK5
#: is not the default: it ships with its products installed, and whoever
#: installs an SMP package there sets TGTVOL=TK5RES and DLBVOL=TK5DLB.
DEFAULT_TARGET_VOLUME = "MVSRES"
DEFAULT_DLIB_VOLUME = "SMP000"

_VOLSER_RE = re.compile(r"^[A-Z0-9@#$]{1,6}$")


@dataclass(frozen=True)
class Smp:
    """The SMP4 side of the descriptor."""

    fmid: str
    system: str
    lklib: str       # DSN of the staging load library the APPLY reads
    target: str      # DSN the load modules are installed into
    distlib: str     # DSN of the distribution library backing them
    prereq: tuple[str, ...] = ()
    delete: tuple[str, ...] = ()
    accept_fmid: bool = True
    procedure: str | None = None   # key into SMPAPP_PROCEDURES, if pinned
    target_volume: str = DEFAULT_TARGET_VOLUME  # default of TGTVOL
    dlib_volume: str = DEFAULT_DLIB_VOLUME      # default of DLBVOL

    @property
    def lklib_dd(self) -> str:
        return ddname_of(self.lklib)

    @property
    def target_dd(self) -> str:
        return ddname_of(self.target)

    @property
    def distlib_dd(self) -> str:
        return ddname_of(self.distlib)


@dataclass(frozen=True)
class Distribution:
    smp: Smp
    libraries: tuple[Library, ...] = ()
    readme: str | None = None
    extra: tuple[str, ...] = ()

    def allocated_datasets(self) -> list[str]:
        """Datasets the allocation job must create up front.

        Only the two SMP writes into: the target library its copy step fills,
        and the distribution library ACCEPT fills.  Everything else arrives by
        TSO RECEIVE, which allocates its own target and *refuses to merge* into
        an existing one -- pre-allocating those would break the install.
        """
        return [self.smp.target, self.smp.distlib]

    def received_datasets(self) -> list[str]:
        """Datasets TSO RECEIVE creates from an XMIT, in install order.

        The staging library first because the APPLY reads the modules from it,
        then one per shipped directory.
        """
        return [self.smp.lklib] + [lib.target for lib in self.libraries]

    def datasets(self) -> list[str]:
        return self.allocated_datasets() + self.received_datasets()


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------

_DIST_KEYS = {"readme", "extra", "smp", "library"}
_SMP_KEYS = {"fmid", "system", "lklib", "target", "distlib", "prereq",
             "delete", "accept_fmid", "procedure", "target_volume", "dlib_volume"}
_LIB_KEYS = {"dir", "target", "distlib"}


def _reject_unknown(section: dict, known: set[str], where: str) -> None:
    """Fail on a key we do not understand.

    A typo in a dataset name is a job that fails loudly; a typo in a *key* is
    a setting that silently does not apply.  mbttoolchain.resolve() takes the
    same line with [toolchain].
    """
    unknown = sorted(set(section) - known)
    if unknown:
        raise DistributionError(
            f"unknown {where} key(s): {', '.join(unknown)} "
            f"(known: {', '.join(sorted(known))})"
        )


def _require(section: dict, key: str, where: str):
    if key not in section:
        raise DistributionError(f"{where}: '{key}' is required")
    return section[key]


def parse(cfg: dict, vrm: str) -> Distribution | None:
    """Build a Distribution from parsed project.toml, or None if absent.

    `vrm` replaces the `@VRM@` placeholder in every dataset name, so a
    project.toml never has to repeat the version (`UFSD.@VRM@.LINKLIB` ->
    `UFSD.V1R1M1.LINKLIB`).
    """
    dist = cfg.get("distribution")
    if not dist:
        return None
    _reject_unknown(dist, _DIST_KEYS, "[distribution]")

    def expand(dsn: str, what: str) -> str:
        return check_dsn(str(dsn).replace("@VRM@", vrm).upper(), what)

    smp_cfg = _require(dist, "smp", "[distribution]")
    _reject_unknown(smp_cfg, _SMP_KEYS, "[distribution.smp]")

    fmid = str(_require(smp_cfg, "fmid", "[distribution.smp]")).upper()
    if not _FMID_RE.match(fmid):
        raise DistributionError(
            f"[distribution.smp]: fmid '{fmid}' must be exactly 7 characters, "
            f"alphanumeric, starting with a letter (e.g. TUFS110)"
        )

    prereq = tuple(str(p).upper() for p in smp_cfg.get("prereq", []))
    for p in prereq:
        if not _FMID_RE.match(p):
            raise DistributionError(
                f"[distribution.smp]: prereq '{p}' is not a valid 7-character "
                f"SYSMOD id"
            )

    # The functions this level replaces.  SMP deletes them -- their elements,
    # their inventory entries in whichever zone is being processed -- and the
    # elements become this FMID's.  Without it a successor cannot install at
    # all: SMP keys element ownership on MOD(name), so a SYSMOD that does not
    # own MOD(x) reports NOT SEL, copies nothing, and still ends RC 00.
    delete = tuple(str(d).upper() for d in smp_cfg.get("delete", []))
    for d in delete:
        if not _FMID_RE.match(d):
            raise DistributionError(
                f"[distribution.smp]: delete '{d}' is not a valid 7-character "
                f"SYSMOD id"
            )
    if fmid in delete:
        raise DistributionError(
            f"[distribution.smp]: delete names this SYSMOD's own fmid "
            f"'{fmid}'. A function cannot delete itself -- a new level needs "
            f"a new id, and that id is what deletes the one before it."
        )

    procedure = smp_cfg.get("procedure")
    if procedure is not None and procedure not in SMPAPP_PROCEDURES:
        raise DistributionError(
            f"[distribution.smp]: procedure '{procedure}' is not one of "
            f"{', '.join(sorted(SMPAPP_PROCEDURES))}"
        )

    volumes = {}
    for key, default in (("target_volume", DEFAULT_TARGET_VOLUME),
                         ("dlib_volume", DEFAULT_DLIB_VOLUME)):
        vol = str(smp_cfg.get(key, default)).upper()
        if not _VOLSER_RE.match(vol):
            raise DistributionError(
                f"[distribution.smp]: {key} '{smp_cfg.get(key)}' is not a "
                f"volume serial: 1 to 6 characters, A-Z 0-9 @ # $"
            )
        volumes[key] = vol

    smp = Smp(
        fmid=fmid,
        system=str(_require(smp_cfg, "system", "[distribution.smp]")).upper(),
        lklib=expand(_require(smp_cfg, "lklib", "[distribution.smp]"),
                     "[distribution.smp] lklib"),
        target=expand(_require(smp_cfg, "target", "[distribution.smp]"),
                      "[distribution.smp] target"),
        distlib=expand(_require(smp_cfg, "distlib", "[distribution.smp]"),
                       "[distribution.smp] distlib"),
        prereq=prereq,
        delete=delete,
        accept_fmid=bool(smp_cfg.get("accept_fmid", True)),
        procedure=procedure,
        target_volume=volumes["target_volume"],
        dlib_volume=volumes["dlib_volume"],
    )

    # The staging library is where the APPLY reads the module *from*; the
    # target is where it copies it *to*. Naming them the same dataset would
    # ask SMP to copy a member onto itself.
    if smp.lklib == smp.target:
        raise DistributionError(
            f"[distribution.smp]: lklib and target are both '{smp.lklib}'. "
            f"The staging library the APPLY reads from must be a different "
            f"dataset than the library it installs into."
        )

    libraries = []
    for lib_cfg in dist.get("library", []):
        _reject_unknown(lib_cfg, _LIB_KEYS, "[[distribution.library]]")
        libraries.append(Library(
            dir=str(_require(lib_cfg, "dir", "[[distribution.library]]")),
            target=expand(_require(lib_cfg, "target", "[[distribution.library]]"),
                          "[[distribution.library]] target"),
        ))

    result = Distribution(
        smp=smp,
        libraries=tuple(libraries),
        readme=dist.get("readme"),
        extra=tuple(dist.get("extra", [])),
    )
    _check_ddname_collisions(result)
    render_apply_dds(result)
    return result


def _check_ddname_collisions(dist: Distribution) -> None:
    """Two of our datasets must never share a ddname.

    They are addressed by ddname only, so a collision means one of them is
    simply not reachable -- and renaming does not help if the *last qualifier*
    is what collides (SYS2.UFSD.LINKLIB and UFSD.V1R1M1.LINKLIB are both
    LINKLIB).
    """
    seen: dict[str, str] = {}
    for dsn in dist.datasets():
        dd = ddname_of(dsn)
        if dd in seen and seen[dd] != dsn:
            raise DistributionError(
                f"'{dsn}' and '{seen[dd]}' both yield the ddname '{dd}'. "
                f"SMP addresses libraries by ddname, so one of them would be "
                f"unreachable. Give them different last qualifiers."
            )
        seen[dd] = dsn


# --------------------------------------------------------------------------
# SYSMOD assembly
# --------------------------------------------------------------------------

def _copy_step(step: str, distlib_dd: str, distlib_dsn: str,
               target_dd: str, target_dsn: str, members: list[str]) -> list[str]:
    """One IEBCOPY step of the JCLIN -- the whole point of the exercise.

    This is a *copy* step, not a link-edit step, and that is what tells SMP the
    load module is copied out of the DLIB rather than re-bound.  A link-edit
    step here would re-bind and silently restore attributes ld370 deliberately
    cleared (a `norent` C module re-marked RENT takes an S0C4 on its first
    static store, and only when entered at the READY prompt -- batch and
    IKJEFT01 CALL both survive it).

    Three rules the step has to obey:
      * the copy control statements must be INLINE behind //SYSIN DD * --
        SMP reads them during the JCLIN scan and cannot follow a dataset
      * ddnames must equal the last qualifier of the dataset name
      * SELECT MEMBER=() must be present, or SMP records the DLIB as *totally*
        copied.  That also caps a DLIB at two target libraries -- a third does
        not fail, it silently overwrites the second SYSLIB sub-entry of the
        DLIB entry.  We emit exactly one target, so it cannot arise; a product
        that ever needs a second (LPALIB, say) must split the DLIB at three.

    No SYSUT3/SYSUT4 here: SMP scans this JCL to learn the build description,
    it never executes it.
    """
    lines = [
        f"//{step:<8} EXEC PGM=IEBCOPY",
        f"//{distlib_dd:<8} DD  DISP=SHR,DSN={distlib_dsn}",
        f"//{target_dd:<8} DD  DISP=SHR,DSN={target_dsn}",
        "//SYSIN    DD  *",
        f"  COPY INDD={distlib_dd},OUTDD={target_dd}",
    ]
    lines.extend(_select_member_cards(members))
    lines.append("/*")
    return lines


def _select_member_cards(members: list[str]) -> list[str]:
    """SELECT MEMBER=(...), wrapped so no card passes column 71."""
    return _wrap_names("  SELECT MEMBER=(", members)


def _wrap_names(head: str, names: list[str]) -> list[str]:
    """names as head + "a,b,c)", continued on further cards below column 71."""
    lines: list[str] = []
    cur = head
    for i, m in enumerate(names):
        piece = m + ("," if i < len(names) - 1 else ")")
        # +1 keeps a column of slack under the limit
        if len(cur) + len(piece) > MAX_CARD_COL - 1:
            lines.append(cur)
            cur = " " * len(head) + piece
        else:
            cur += piece
    lines.append(cur)
    return lines


def _mod_statement(mod: str, lklib_dd: str, distlib_dd: str,
                   aliases: list[str]) -> list[str]:
    """The ++MOD statement for one load module, with its aliases if any.

    Aliases travel as TALIAS on the ++MOD, and nothing else changes: with a
    COPY-defined LMOD, SMP copies the aliases along with the module when they
    are named there *and* sit in the LKLIB -- and ld370 --pack puts them
    there.  The JCLIN stays COPY, so nothing is re-bound and AC, RENT/REUS
    and the entry point survive.  SMP records them on the MOD entry
    (TALIAS = ...), in both zones.  Measured on mvsdev 2026-09-27 (mbt#112):
    TTST008 without TALIAS installed the module and silently dropped its
    aliases; TTST009 with it installed true aliases into the target library
    and the DLIB; TTST010, DELETE(TTST009), moved them onto the new module.

    TALIAS gets a card of its own, the form that was measured.  A list split
    over several cards was not, so a list too long for one card is refused
    rather than guessed at.
    """
    head = f"++MOD({mod}) LKLIB({lklib_dd}) DISTLIB({distlib_dd})"
    if not aliases:
        return [head + " ."]
    talias = f"      TALIAS({','.join(aliases)}) ."
    if len(talias) > MAX_CARD_COL:
        raise DistributionError(
            f"module {mod}: TALIAS({','.join(aliases)}) does not fit on one "
            f"card ({len(talias)} columns, limit {MAX_CARD_COL}); splitting "
            f"it over several cards has not been measured (mbt#112)"
        )
    return [head, talias]


def _ver_statement(smp) -> list[str]:
    """The ++VER without its closing period, which follows the comment cards.

    It is one card as long as it fits.  An operand that would run past column
    71 continues on further cards, and DELETE starts a card of its own when it
    does not fit behind the REQ (mbt#403).
    """
    lines = [f"++VER({smp.system})"]
    first = True
    for name, ids in (("REQ", smp.prereq), ("DELETE", smp.delete)):
        if not ids:
            continue
        head = f"{lines[-1]} {name}("
        card = f"{head}{','.join(ids)})"
        if len(card) <= MAX_CARD_COL:
            lines[-1] = card
        elif first:
            lines = _wrap_names(head, list(ids))
        else:
            lines += _wrap_names(f"      {name}(", list(ids))
        first = False
    return lines


def assemble_mcs(dist: Distribution,
                 modules: list[str],
                 product: str,
                 version: str,
                 aliases: dict[str, list[str]] | None = None) -> str:
    """Build the complete SYSMOD as card image text.

    It covers the load modules only -- roughly twenty lines. Sample material
    ships as its own XMIT (see Library), so nothing here comes from a file we
    did not write, which is what keeps the inline delivery safe.

    Args:
        dist:    the parsed descriptor
        modules: MVS member names of the load modules, in project.toml order
        product: project name, for the comment block
        version: project version, for the comment block
        aliases: {module: [alias, ...]} for the modules that have any

    Returns:
        The SYSMOD, ready to go inline behind //SMPPTFIN DD DATA,DLM=.
    """
    smp = dist.smp
    out: list[str] = [f"++FUNCTION({smp.fmid}) ."]

    out.extend(_ver_statement(smp))
    out.append(f"   /* {product} {version}".ljust(65) + "*/")
    out.append("   /* Load modules are copied from the LKLIB, not re-bound.".ljust(65) + "*/ .")

    # ---- JCLIN: the copy step that defines how the modules are installed ----
    out.append("++JCLIN .")
    out.append(f"//{smp.fmid} JOB 1,'{product.upper()[:20]} JCLIN',"
               f"MSGLEVEL=1,CLASS=A")
    out.extend(_copy_step("COPYLOAD", smp.distlib_dd, smp.distlib,
                          smp.target_dd, smp.target, modules))

    # ---- Elements ----
    # Whole load modules only. A single object ++MOD against a copy-defined
    # LMOD would make SMP bind that object alone, with no INCLUDE of the
    # current version -- the module would be destroyed, not updated.
    aliases = aliases or {}
    for mod in modules:
        out.extend(_mod_statement(mod, smp.lklib_dd, smp.distlib_dd,
                                  aliases.get(mod, [])))

    text = "\n".join(out) + "\n"
    check_card_text(text, f"generated SYSMOD {smp.fmid}")
    for n, line in enumerate(out, 1):
        if line.startswith(INSTREAM_DELIMITER):
            raise DistributionError(
                f"generated SYSMOD {smp.fmid}: line {n} starts with "
                f"'{INSTREAM_DELIMITER}', which terminates the "
                f"//SMPPTFIN DD DATA stream carrying it -- the rest of the "
                f"SYSMOD would be read as JCL:\n    {line}"
            )
    return text


# --------------------------------------------------------------------------
# JCL fragments
# --------------------------------------------------------------------------

def _arrange_apply_dds(dist: Distribution, order: tuple[str, ...]) -> list[str]:
    """The DD lines of the APPLY/ACCEPT step for one procedure's DD order."""
    overrides: list[tuple[str, str]] = []
    additions: list[tuple[str, str]] = []
    # Only the three libraries SMP itself touches: it reads the modules from
    # the staging library, copies them into the target, and ACCEPT files them
    # in the DLIB. A shipped sample library is none of SMP's business.
    for dsn in (dist.smp.target, dist.smp.lklib, dist.smp.distlib):
        dd = ddname_of(dsn)
        (overrides if dd in order else additions).append((dd, dsn))
    overrides.sort(key=lambda o: order.index(o[0]))
    return [f"//{SMP_PROC_STEP}.{dd:<8} DD  DISP=SHR,DSN={dsn}"
            for dd, dsn in overrides + additions]


def render_apply_dds(dist: Distribution) -> str:
    """The DD block for an APPLY/ACCEPT step, in the only order that works.

    JCL requires the DDs that *override* one the procedure already has to
    come first and in the procedure's own order, and every DD *added* to the
    step after them.  Get it wrong and the override is not an override at
    all: both datasets are allocated under the same ddname, SMP uses the
    procedure's, and every message still names the ddname we intended -- so
    the log does not show the mistake.  The order is the procedure's, taken
    from SMPAPP_PROCEDURES (`[distribution.smp] procedure`).

    Without `procedure` the block is arranged for every known procedure and
    used if they agree.  If they do not (a DD that one procedure has and the
    other lacks, such as ASAMPLIB), no block is right for both systems, and
    guessing is the silent failure -- so that is an error.
    """
    procedure = dist.smp.procedure
    if procedure is not None:
        return "\n".join(_arrange_apply_dds(dist, SMPAPP_PROCEDURES[procedure]))
    blocks = {name: _arrange_apply_dds(dist, order)
              for name, order in SMPAPP_PROCEDURES.items()}
    if len({tuple(b) for b in blocks.values()}) > 1:
        raise DistributionError(
            "[distribution.smp]: the DD overrides of the SMPAPP step depend "
            "on the system: the MVS/CE and TK5 procedures list different "
            "DDs, and for "
            + ", ".join(sorted(ddname_of(d) for d in (
                dist.smp.target, dist.smp.lklib, dist.smp.distlib)))
            + " the right order is not the same on both. Set `procedure` "
            f"({', '.join(sorted(SMPAPP_PROCEDURES))}) to the system the "
            "package installs on."
        )
    return "\n".join(next(iter(blocks.values())))


def render_catalog_check(dist: Distribution) -> str:
    """SYSIN of the CHECK step in front of the allocation.

    Allocating over a name the catalog already has ends RC 0 with
    NOT CATLGD 2 and an uncataloged duplicate on another volume, so the job
    looks first.  LISTCAT ends 0 for a name it finds and 4 for one it does
    not; any name found raises MAXCC to 8, and a MAXCC of 4 at the end means
    none was found.
    """
    lines = []
    for dsn in dist.allocated_datasets():
        lines.append(f"  LISTCAT ENTRIES({dsn})")
        lines.append("  IF LASTCC = 0 THEN SET MAXCC = 8")
    lines.append("  IF MAXCC = 4 THEN SET MAXCC = 0")
    return "\n".join(lines)


def render_alloc_dds(dist: Distribution) -> str:
    """DD block for the IEFBR14 allocation step.

    DISP=(NEW,CATLG,DELETE) and no IDCAMS DELETE anywhere: once the FMID has
    been accepted the DLIB holds the accepted copy of every module, and a
    re-run that deleted it would leave the CDS saying "accepted" with an empty
    library behind it.  Space is in cylinders -- a track primary hits the
    16-extent limit long before the volume is full, and the resulting SB37
    reads like a full volume.  Every library names its volume through a
    symbolic of the job's PROC: &TGTVOL for the target, &DLBVOL for the
    distribution library.
    """
    lines = []
    for dsn in dist.allocated_datasets():
        dd = ddname_of(dsn)
        sym = "&DLBVOL" if dsn == dist.smp.distlib else "&TGTVOL"
        lines.append(f"//{dd:<8} DD  DSN={dsn},DISP=(NEW,CATLG,DELETE),")
        lines.append(f"//            UNIT=SYSDA,VOL=SER={sym},SPACE=(CYL,(5,2,20)),")
        lines.append(f"//            DCB=(DSORG=PO,RECFM=U,BLKSIZE=15040)")
    return "\n".join(lines)


#: Prefix of the placeholder dataset names an operator has to replace in a
#: generated install job.  Deliberately not a plausible default: it cannot be
#: mistaken for something that might work, and one search finds every one.
XMIT_EDIT_PREFIX = "CHANGE.ME"


def receive_plan(dist: Distribution, xmit_files: dict[str, str]
                 ) -> list[tuple[str, str, str, str]]:
    """Work out the RECEIVE steps: (step name, target DSN, placeholder, file).

    Order matters: the staging library first, because the APPLY reads the
    load modules out of it.

    Args:
        xmit_files: {target DSN -> name of the shipped XMIT file}, so the job
                    can tell the operator which file belongs on which line.
    """
    plan = []
    for i, dsn in enumerate(dist.received_datasets()):
        dd = ddname_of(dsn)
        plan.append((f"RECV{i + 1}", dsn,
                     f"{XMIT_EDIT_PREFIX}.{dd}", xmit_files.get(dsn, "?")))
    return plan


def render_receive_steps(plan: list[tuple[str, str, str, str]]) -> str:
    """The TSO RECEIVE steps that unpack the shipped XMITs.

    Each is a batch IKJEFT01 step naming its own target on the RECEIVE
    command, so the dataset ends up where the rest of the job expects it --
    the XMIT's own restore name and the submitter's TSO prefix never enter
    into it.  The same shape mbtdeploy.py has run in production.

    A DELETE precedes them because RECEIVE refuses to merge into an existing
    dataset; without it the job would run exactly once.  Only these targets
    are ever deleted -- never the target library, and never the DLIB, which
    after an ACCEPT holds the accepted copy of every module.
    """
    lines = [
        "//* The RECEIVE targets are deleted first: TSO RECEIVE refuses to",
        "//* merge into an existing dataset, so without this the job would",
        "//* run exactly once. SET MAXCC=0 keeps a first run, where none of",
        "//* them exists yet, from failing on the DELETEs.",
        "//*",
        "//DELOLD  EXEC PGM=IDCAMS",
        "//SYSPRINT DD  SYSOUT=*",
        "//SYSIN    DD  *",
    ]
    for _step, dsn, _ph, _f in plan:
        lines.append(f"  DELETE {dsn} NONVSAM SCRATCH PURGE")
    lines += ["  SET MAXCC=0", "/*"]
    for step, dsn, placeholder, fname in plan:
        lines += [
            "//*",
            f"//* {fname}",
            f"//*   -> {dsn}",
            f"//{step:<7} EXEC PGM=IKJEFT01,DYNAMNBR=20",
            "//SYSTSPRT DD  SYSOUT=*",
            "//SYSTSIN  DD  *",
            f"  RECEIVE INDSN('{placeholder}') -",
            f"    /* VOLUME('{XMIT_EDIT_PREFIX}') */ -",
            f"    DATASET('{dsn}')",
            "/*",
        ]
    return "\n".join(lines)


# The COND of every step behind the GUARD of the accept job.  The GUARD ends 0
# when the SYSMOD is in the CDS and 4 when it is not; a step whose COND names
# only a bypassed step is not held back, so each one names the GUARD itself.
ACCEPT_GUARD_COND = "(0,NE,GUARD.HMASMP)"


def render_guard_step(dist: Distribution) -> str:
    """The first step of the accept job.

    The CDS entry of a SYSMOD is made by the APPLY and taken out again by a
    RESTORE, so LIST ends 0 exactly while the SYSMOD is applied.  NOTAPPL turns
    the 4 into a failed job with a message, because a bare 4 is also how a good
    run with prereq ends.
    """
    fmid = dist.smp.fmid
    return "\n".join([
        "//*",
        f"//* ---- GUARD: is {fmid} applied? " + "-" * (38 - len(fmid)),
        "//* SMP lists the SYSMOD from the target zone. The APPLY enters it",
        "//* there and a RESTORE takes it out again. LIST ends 0 when it is",
        "//* there and 4 when it is not. Only 0 goes on to the ACCEPT.",
        "//*",
        "//GUARD   EXEC SMPAPP",
        "//SMPCNTL  DD  *",
        f" LIST CDS SYSMOD({fmid}) .",
        "/*",
        "//*",
        "//* Reached only when the SYSMOD is not applied: the job fails here,",
        "//* and the ACCEPT and the CLEANUP do not run.",
        "//*",
        "//NOTAPPL EXEC PGM=IDCAMS,COND=(4,NE,GUARD.HMASMP)",
        "//SYSPRINT DD  SYSOUT=*",
        "//SYSIN    DD  *",
        f"  /* {fmid} IS NOT APPLIED: NOTHING ACCEPTED, NOTHING SCRATCHED */",
        "  SET MAXCC=8",
        "/*",
    ])


def render_accept_step(dist: Distribution) -> str:
    """The ACCEPT step of the accept job.

    With a prerequisite (prereq) the ACCEPT carries BYPASS(REQ).  APPLY checks
    a requisite against the CDS, ACCEPT against the ACDS, and a prerequisite
    that is applied but can never be accepted (a usermod whose own requisite is
    not accepted) would make ACCEPT end RC 12 for good.  BYPASS(REQ) covers
    this one ACCEPT S(<FMID>) only; APPLY CHECK and APPLY, in the install job,
    keep checking.
    """
    bypass = " BYPASS(REQ)" if dist.smp.prereq else ""
    return (
        "//*\n"
        "//* ---- ACCEPT -------------------------------------------------------\n"
        "//* Accepting the FMID once fills the distribution library, so a\n"
        "//* later RESTORE has a previous level to go back to. Without it\n"
        "//* a RESTORE would DELETE the module instead of reverting it.\n"
        "//* Service (PTFs) is deliberately never accepted.\n"
        "//*\n"
        f"//ACCEPT  EXEC SMPAPP,COND={ACCEPT_GUARD_COND}\n"
        f"{render_apply_dds(dist)}\n"
        "//SMPCNTL  DD  *\n"
        f" ACCEPT S({dist.smp.fmid}){bypass} DIS(WRITE) .\n"
        "/*"
    )


def bypass_note(dist: Distribution) -> str:
    """Why the ACCEPT bypasses REQ and what the expected end is, for the
    header of the accept job; empty without prereq.  It follows a "//*" card,
    hence the leading newline."""
    if not dist.smp.prereq:
        return ""
    return (
        "\n//* BYPASS(REQ) ON THE ACCEPT\n"
        "//*   This SYSMOD names a prerequisite (++VER ... REQ). APPLY checked\n"
        "//*   it against the CDS and still does. ACCEPT checks a requisite\n"
        "//*   again, against the ACDS, and a prerequisite that is applied but\n"
        "//*   cannot be accepted (a usermod whose own requisite is not\n"
        "//*   accepted) would fail this step for good. So the ACCEPT bypasses\n"
        "//*   REQ, for this one SYSMOD only.\n"
        "//*   The expected end of this job is RC 04, with the message\n"
        "//*     HMA3590     --- <id> REQ BYPASSED\n"
        "//*   for each prerequisite."
    )


def staging_deletes(dist: Distribution) -> list[str]:
    """The DELETE statements that remove the staging library."""
    return [f"DELETE {dist.smp.lklib} NONVSAM SCRATCH PURGE"]


# SMP refuses to RESTORE a function whose APPLY deleted another SYSMOD (RC 12,
# HMA2452), before the ACCEPT as well (mbt#397).  Only a package with a delete
# list can do that, and only on a system that had one of the named levels, so
# the texts below are conditions; without delete they stay as they were.


def no_restore_note(dist: Distribution) -> str:
    """The warning in the header of the install job, before the APPLY; empty
    without delete.  It follows a "//*" card, hence the leading newline."""
    if not dist.smp.delete:
        return ""
    note = (
        "\n//*\n"
        "//* NO RESTORE AFTER AN UPGRADE -- READ BEFORE YOU SUBMIT\n"
        "//*   If this install replaces an earlier release, SMP refuses a\n"
    )
    if not dist.smp.accept_fmid:
        return note + (
            "//*   RESTORE of this one: RC 12 with HMA2452. Before you submit this\n"
            "//*   job, take a copy of the libraries of the product and of the SMP\n"
            "//*   data sets, together.\n"
            "//*   After a first install a RESTORE works."
        )
    return note + (
        "//*   RESTORE of this one: RC 12 with HMA2452, even before the\n"
        "//*   ACCEPT. Before you submit this job, take a copy of the\n"
        "//*   libraries of the product and of the SMP data sets, together.\n"
        "//*   After a first install a RESTORE works until the ACCEPT."
    )


def rerun_note(dist: Distribution) -> str:
    """The limit of the RESTORE named under SUBMITTED AGAIN."""
    if not dist.smp.delete:
        return ""
    return (
        " SMP refuses that RESTORE (RC 12,\n"
        "//*   HMA2452) if this install replaced an earlier release."
    )


def accept_restore_text(dist: Distribution) -> str:
    """What the header of the accept job says about the RESTORE that the
    ACCEPT gives up."""
    if not dist.smp.delete:
        return (
            "//*   Until the ACCEPT a RESTORE can still take the function out\n"
            "//*   again. ACCEPT is the point without a way back, so the decision\n"
            "//*   is yours and the install job does not make it for you."
        )
    return (
        "//*   After a first install a RESTORE can still take the function\n"
        "//*   out again until the ACCEPT. If this install replaced an\n"
        "//*   earlier release, SMP refuses that RESTORE with RC 12 and\n"
        "//*   HMA2452, even before the ACCEPT. The ACCEPT cannot be undone,\n"
        "//*   so the decision is yours and the install job does not make it\n"
        "//*   for you."
    )


def render_install_end(dist: Distribution, accept_job: str) -> str:
    """The end of the install job when the ACCEPT is a job of its own: what
    to do next, and how to remove the staging library for someone who never
    accepts."""
    applied = [
        "//* The function is APPLIED, not accepted: a RESTORE can still take it",
        "//* out again. Try the product. When you want to keep this level,",
    ]
    final = "//* ACCEPT is the point without a way back, so the decision is yours."
    never = [
        "//* If you RESTORE it, or never ACCEPT it, scratch the staging",
        "//* library yourself, with IDCAMS:",
    ]
    if dist.smp.delete:
        applied = [
            "//* The function is APPLIED, not accepted. After a first install a",
            "//* RESTORE can still take it out again. If this install replaced an",
            "//* earlier release, SMP refuses the RESTORE: RC 12 with HMA2452.",
            "//* Try the product. When you want to keep this level,",
        ]
        final = "//* The ACCEPT cannot be undone, so the decision is yours."
        never = [
            "//* If you RESTORE it (a first install only), or never ACCEPT it,",
            "//* scratch the staging library yourself, with IDCAMS:",
        ]
    lines = [
        "//*",
        "//* ---- WHAT NEXT ----------------------------------------------------",
        *applied,
        "//* submit",
        f"//*     {accept_job}",
        final,
        "//* That job scratches the staging library, which stays until then.",
        "//*",
        *never,
    ]
    lines += [f"//*     {d}" for d in staging_deletes(dist)]
    return "\n".join(lines)


#: COND test holding every step behind the SMP RECV back.  A COND naming a
#: step that did not run is not made, so each step names all the steps before
#: it, not only the one directly in front.
RECV_GATE = "0,NE,RECV.HMASMP"
APPLYCHK_GATE = "0,NE,APPLYCHK.HMASMP"


def cond_list(*tests: str) -> str:
    """The COND parameter for one or more tests, each "rc,op,step"."""
    if len(tests) == 1:
        return f"({tests[0]})"
    return "((" + "),(".join(tests) + "))"


def pre_recv_gates(last_recv: str) -> tuple:
    """The COND tests on the steps before the SMP RECV that can bypass it:
    the last TSO RECEIVE.  The RECV names it; so does every SMP step behind
    the RECV, because a COND test against a step that was bypassed is not
    made, and a step naming only the RECV would run behind a skipped one.
    The RECEIVEs before the last are not named (JCL takes eight tests on a
    COND at most): DELOLD scratches every staging library first, so the
    APPLYCHK of a run in which one of them failed has no data set to
    allocate under that library's DD and ends the job there."""
    return (f"0,NE,{last_recv}",)


def cond_card(head: str, tests: tuple) -> str:
    """The EXEC card of a step with its COND tests, each "rc,op,step".  A card
    is read to column 71, so the tests that do not fit continue on the next
    card, from column 16, as many on each as fit."""
    if len(tests) == 1:
        return head + cond_list(*tests)
    cont = "//             "
    cards: list[str] = []
    line, on_card = head + "(", 0
    for i, t in enumerate(tests):
        item = f"({t})" + (")" if i == len(tests) - 1 else ",")
        if on_card and len(line) + len(item) > MAX_CARD_COL:
            cards.append(line)
            line, on_card = cont, 0
        line += item
        on_card += 1
    return "\n".join([*cards, line])


def render_cleanup_step(dist: Distribution, after_step: str,
                        gates: tuple = ()) -> str:
    """Scratch the staging library once SMP has taken what it needs from it.

    The staging library is a delivery channel, not a system component -- the
    same role a RELFILE plays for a tape product.  SMP reads the modules out
    of it during APPLY and ACCEPT and never again; RESTORE takes its copy from
    the distribution library.

    Leaving it behind is worse than untidy.  A load library holding the same
    members invites a STEPLIB pointed at it, and a later PTF then updates the
    target library while that job quietly keeps running the superseded copy.

    Only ever this one dataset: the target library holds the installed
    modules, and after an ACCEPT the distribution library holds the accepted
    copy -- scratching either would leave the SMP inventory describing an
    install that is no longer there (F5).
    """
    if dist.smp.lklib in dist.allocated_datasets():   # belt and braces
        raise DistributionError(
            f"refusing to generate a cleanup step for {dist.smp.lklib}: "
            f"it is one of the libraries SMP installs into"
        )
    # BYPASS(REQ) ends the ACCEPT at RC 4 by design (REQ BYPASSED)
    rc = "4,LT" if after_step == "ACCEPT.HMASMP" and dist.smp.prereq else "0,NE"
    if after_step == "ACCEPT.HMASMP":
        step = ["//CLEANUP EXEC PGM=IDCAMS,",
                f"//             COND=({ACCEPT_GUARD_COND},({rc},{after_step}))"]
    else:
        step = [cond_card("//CLEANUP EXEC PGM=IDCAMS,COND=",
                          (f"{rc},{after_step}", *gates))]
    return "\n".join([
        "//*",
        "//* ---- remove the staging library -----------------------------------",
        "//* Only reached when everything above worked. Comment the step out",
        "//* if you would rather keep the shipped modules on the system.",
        "//*",
        *step,
        "//SYSPRINT DD  SYSOUT=*",
        "//SYSIN    DD  *",
        *[f"  {d}" for d in staging_deletes(dist)],
        "/*",
        "//",
    ])


def job_name(product: str, suffix: str) -> str:
    """The job name of an operator job: product base plus a 3-char suffix.

    The base is the product name as a qualifier (mvs_qualifier) cut to 5
    characters, so the suffix always survives the 8-character limit: a
    brexx370 package gets BREXXALC and BREXXINS, not two jobs both named
    BREXX370 that cannot be told apart in the spool (#130).  Names of 5
    characters or fewer are unchanged (UFSDALC, MVSMFINS).
    """
    return mvs_qualifier(product)[:8 - len(suffix)] + suffix.upper()


def jobcard(jobname: str, programmer: str, msgclass: str = "H") -> str:
    """A JOB card for a job the *operator* submits.

    MSGCLASS defaults to H, not A: on a system where class A is purged on
    completion a failed install job becomes unfindable and looks as though it
    never ran.
    """
    jn = jobname[:8].upper()
    if len(programmer) > MAX_PROGRAMMER_NAME:
        raise DistributionError(
            f"job card programmer name '{programmer}' is "
            f"{len(programmer)} characters; more than {MAX_PROGRAMMER_NAME} "
            f"is IEF642I EXCESSIVE PARAMETER LENGTH and the job never runs"
        )
    return (f"//{jn:<8} JOB (SYS),'{programmer}',\n"
            f"//             CLASS=A,MSGCLASS={msgclass},MSGLEVEL=(1,1),\n"
            f"//             REGION=4096K")

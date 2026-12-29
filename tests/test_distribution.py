"""Tests for mbt/distribution.py -- the SMP4 distribution descriptor.

Most of these guard a specific failure that cost a day in the smptest
prototype (SMP-COOKBOOK.md section 6). They are all pure text checks, so the
whole SMP generator is verifiable without touching MVS -- which matters,
because the failures they cover are the silent kind: SMP reports success and
the module is in the wrong library, or truncated, or never copied at all.
"""

import itertools
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import mbtdist
from mbt import distribution as D


def _cfg(**smp_overrides):
    """A minimal valid [distribution], shaped like ufsd's."""
    smp = {
        "fmid": "TUFS110",
        "system": "Z038",
        "lklib": "UFSD.@VRM@.UFSDLOAD",
        "target": "UFSD.@VRM@.LINKLIB",
        "distlib": "UFSD.@VRM@.AUFSDLOD",
    }
    smp.update(smp_overrides)
    return {
        "distribution": {
            "smp": smp,
            "library": [{"dir": "samplib", "target": "UFSD.@VRM@.SAMPLIB"}],
        }
    }


class ParseTest(unittest.TestCase):
    def test_absent_section_returns_none(self):
        self.assertIsNone(D.parse({"project": {"name": "x"}}, "V1R0M0"))

    def test_vrm_is_expanded_everywhere(self):
        dist = D.parse(_cfg(), "V1R1M1")
        self.assertEqual(dist.smp.target, "UFSD.V1R1M1.LINKLIB")
        self.assertEqual(dist.libraries[0].target, "UFSD.V1R1M1.SAMPLIB")

    def test_ddnames_come_from_the_last_qualifier(self):
        dist = D.parse(_cfg(), "V1R1M1")
        self.assertEqual(dist.smp.lklib_dd, "UFSDLOAD")
        self.assertEqual(dist.smp.target_dd, "LINKLIB")
        self.assertEqual(dist.libraries[0].target_dd, "SAMPLIB")

    def test_unknown_keys_are_fatal(self):
        for where, patch in (
            ("distribution", {"redme": "x"}),
            ("smp", {"targt": "A.B.C"}),
            ("library", {"drin": "samplib"}),
        ):
            cfg = _cfg()
            if where == "distribution":
                cfg["distribution"].update(patch)
            elif where == "smp":
                cfg["distribution"]["smp"].update(patch)
            else:
                cfg["distribution"]["library"][0].update(patch)
            with self.assertRaises(D.DistributionError, msg=where):
                D.parse(cfg, "V1R1M1")

    def test_missing_required_key_is_fatal(self):
        cfg = _cfg()
        del cfg["distribution"]["smp"]["fmid"]
        with self.assertRaises(D.DistributionError):
            D.parse(cfg, "V1R1M1")

    def test_fmid_must_be_seven_alphanumeric_starting_with_a_letter(self):
        for bad in ("TUFS11", "TUFS1100", "1UFS110", "TUFS-10"):
            with self.assertRaises(D.DistributionError, msg=bad):
                D.parse(_cfg(fmid=bad), "V1R1M1")
        self.assertEqual(D.parse(_cfg(fmid="tufs110"), "V1R1M1").smp.fmid,
                         "TUFS110")


class DatasetRoleTest(unittest.TestCase):
    """Which datasets are allocated up front, and which RECEIVE creates.

    Getting this backwards breaks the install: TSO RECEIVE refuses to merge
    into an existing dataset, so pre-allocating a RECEIVE target makes the
    step fail.
    """

    def setUp(self):
        self.dist = D.parse(_cfg(), "V1R1M1")

    def test_only_the_smp_libraries_are_allocated(self):
        self.assertEqual(self.dist.allocated_datasets(),
                         ["UFSD.V1R1M1.LINKLIB", "UFSD.V1R1M1.AUFSDLOD"])

    def test_receive_targets_are_not_allocated(self):
        for dsn in self.dist.received_datasets():
            self.assertNotIn(dsn, self.dist.allocated_datasets())

    def test_staging_library_is_received_first(self):
        # The APPLY reads the load modules out of it.
        self.assertEqual(self.dist.received_datasets()[0],
                         "UFSD.V1R1M1.UFSDLOAD")
        self.assertIn("UFSD.V1R1M1.SAMPLIB", self.dist.received_datasets())


class TrapTest(unittest.TestCase):
    """One test per trap the cookbook records."""

    def test_staging_and_target_may_not_be_the_same_dataset(self):
        # Asking SMP to copy a member onto itself.
        with self.assertRaises(D.DistributionError):
            D.parse(_cfg(lklib="UFSD.@VRM@.LINKLIB"), "V1R1M1")

    def test_smptlib_is_rejected(self):
        # F9: SMPAPP/SMPREC already define SMPTLIB; the collision is silent.
        with self.assertRaises(D.DistributionError) as cm:
            D.parse(_cfg(lklib="UFSD.@VRM@.SMPTLIB"), "V1R1M1")
        self.assertIn("SMPTLIB", str(cm.exception))

    def test_two_datasets_may_not_share_a_ddname(self):
        # Renaming the middle qualifier does not help -- the *last* one is
        # what SMP addresses.
        cfg = _cfg()
        cfg["distribution"]["library"][0]["target"] = "SYS2.OTHER.LINKLIB"
        with self.assertRaises(D.DistributionError) as cm:
            D.parse(cfg, "V1R1M1")
        self.assertIn("LINKLIB", str(cm.exception))

    def test_job_card_programmer_name_is_capped(self):
        # F3: longer is IEF642I and the job never runs.
        D.jobcard("UFSDINS", "X" * D.MAX_PROGRAMMER_NAME)
        with self.assertRaises(D.DistributionError):
            D.jobcard("UFSDINS", "X" * (D.MAX_PROGRAMMER_NAME + 1))

    def test_job_card_region_covers_the_receive_steps(self):
        # #106: the RECEIVE steps' IEBCOPY runs out of buffer storage
        # (IEB135I) at a 512K class default.  Their EXEC carries no REGION of
        # its own because the JOB card's applies to every step of the job.
        self.assertIn("REGION=4096K", D.jobcard("UFSDINS", "UFSD INSTALL"))


class JobNameTest(unittest.TestCase):
    """#130: the ALC/INS suffix must survive the 8-character job name."""

    def test_short_names_are_unchanged(self):
        self.assertEqual(D.job_name("ufsd", "ALC"), "UFSDALC")
        self.assertEqual(D.job_name("mvsmf", "INS"), "MVSMFINS")

    def test_long_name_keeps_both_jobs_apart(self):
        alc = D.job_name("brexx370", "ALC")
        ins = D.job_name("brexx370", "INS")
        self.assertEqual((alc, ins), ("BREXXALC", "BREXXINS"))

    def test_six_characters_no_longer_cut_the_suffix(self):
        self.assertEqual(D.job_name("rexx370", "ALC"), "REXX3ALC")
        self.assertEqual(D.job_name("nsf370", "INS"), "NSF37INS")

    def test_invalid_characters_are_dropped(self):
        self.assertEqual(D.job_name("my-prod", "INS"), "MYPROINS")


class CardTextTest(unittest.TestCase):
    def test_the_generated_limit_is_column_71(self):
        # We emit JCL as well as MCS, and a JCL statement stops at 71 (72 is
        # its continuation column). MCS itself goes to 72 -- measured, see
        # MAX_MCS_COL -- but holding our own output to the stricter of the two
        # costs nothing.
        self.assertEqual(D.MAX_CARD_COL, 71)
        self.assertEqual(D.MAX_MCS_COL, 72)
        D.check_card_text("x" * 71, "t")
        with self.assertRaises(D.DistributionError) as cm:
            D.check_card_text("x" * 72, "t")
        self.assertIn("column 72", str(cm.exception))

    def test_trailing_blanks_do_not_count(self):
        D.check_card_text("x" * 71 + "     ", "t")

    def test_tabs_are_rejected(self):
        with self.assertRaises(D.DistributionError):
            D.check_card_text("//SYSIN\tDD *", "t")

    def test_non_ascii_is_rejected(self):
        # ufsd commit b61fb69 had to strip UTF-8 em dashes out of samplib for
        # exactly this reason.
        with self.assertRaises(D.DistributionError) as cm:
            D.check_card_text("ROOT DSN(UFSD.ROOT) — the root", "t")
        self.assertIn("U+2014", str(cm.exception))


class MemberNameTest(unittest.TestCase):
    def test_derivation_matches_xmit370(self):
        self.assertEqual(D.member_name("samplib/ufsdprm0"), "UFSDPRM0")
        self.assertEqual(D.member_name("jcl/alloc.jcl"), "ALLOC")
        self.assertEqual(D.member_name("samplib/ufsd#cmd"), "UFSD#CMD")

    def test_invalid_names_are_rejected(self):
        for bad in ("samplib/toolongname", "samplib/9lives", "samplib/a-b"):
            with self.assertRaises(D.DistributionError, msg=bad):
                D.member_name(bad)


class AssembleTest(unittest.TestCase):
    def setUp(self):
        self.dist = D.parse(_cfg(), "V1R1M1")
        self.modules = ["UFSD", "UFSDSSIR", "UFSDCLNP", "UFSFMT"]
        self.mcs = D.assemble_mcs(self.dist, self.modules, "ufsd", "1.1.1")

    def test_shape(self):
        self.assertTrue(self.mcs.startswith("++FUNCTION(TUFS110) ."))
        self.assertIn("++VER(Z038)", self.mcs)
        self.assertIn("++JCLIN .", self.mcs)

    def test_one_mod_per_module_via_lklib(self):
        for m in self.modules:
            self.assertIn(
                f"++MOD({m}) LKLIB(UFSDLOAD) DISTLIB(AUFSDLOD) .", self.mcs)

    def test_aliases_travel_as_talias_in_the_measured_form(self):
        # #112, TTST009 on mvsdev: exactly this shape installed true aliases.
        mcs = D.assemble_mcs(self.dist, ["UFSD", "UFSDSSIR"], "ufsd", "1.1.1",
                             {"UFSD": ["UFSDA1", "UFSDA2"]})
        self.assertIn("++MOD(UFSD) LKLIB(UFSDLOAD) DISTLIB(AUFSDLOD)\n"
                      "      TALIAS(UFSDA1,UFSDA2) .\n", mcs)
        # a module without aliases is emitted as before
        self.assertIn("++MOD(UFSDSSIR) LKLIB(UFSDLOAD) DISTLIB(AUFSDLOD) .\n",
                      mcs)
        # the JCLIN stays COPY: an alias is not a member of its own
        self.assertIn("SELECT MEMBER=(UFSD,UFSDSSIR)", mcs)

    def test_no_aliases_leaves_the_sysmod_unchanged(self):
        self.assertEqual(
            D.assemble_mcs(self.dist, self.modules, "ufsd", "1.1.1", {}),
            self.mcs)
        self.assertNotIn("TALIAS", self.mcs)

    def test_talias_that_needs_two_cards_is_refused(self):
        # a list split over cards was not measured
        seven = [f"ALIAS{i:03d}" for i in range(7)]
        with self.assertRaises(D.DistributionError) as cm:
            D.assemble_mcs(self.dist, ["UFSD"], "ufsd", "1.1.1",
                           {"UFSD": seven})
        self.assertIn("UFSD", str(cm.exception))

    def test_six_eight_character_aliases_still_fit(self):
        six = [f"ALIAS{i:03d}" for i in range(6)]
        mcs = D.assemble_mcs(self.dist, ["UFSD"], "ufsd", "1.1.1",
                             {"UFSD": six})
        self.assertIn("TALIAS(ALIAS000,", mcs)

    def test_the_sample_library_is_not_in_the_sysmod(self):
        # It ships as its own XMIT, so nothing in the SYSMOD comes from a file
        # we did not write -- which is what keeps inline delivery safe.
        self.assertNotIn("++MAC", self.mcs)
        self.assertNotIn("SAMPLIB", self.mcs)

    def test_jclin_is_a_copy_step_not_a_linkedit(self):
        # The whole mechanism: a copy step is what makes SMP copy the
        # host-bound module instead of re-binding it.
        self.assertIn("EXEC PGM=IEBCOPY", self.mcs)
        self.assertNotIn("IEWL", self.mcs)
        self.assertIn("COPY INDD=AUFSDLOD,OUTDD=LINKLIB", self.mcs)

    def test_select_member_is_always_present(self):
        # Without it SMP records the DLIB as *totally* copied.
        self.assertEqual(self.mcs.count("SELECT MEMBER=("), 1)
        for m in self.modules:
            self.assertIn(m, self.mcs.split("SELECT MEMBER=(")[1])

    def test_prereq_becomes_req(self):
        dist = D.parse(_cfg(prereq=["TUFS110"]), "V1R1M1")
        mcs = D.assemble_mcs(dist, ["X"], "p", "1.0.0")
        self.assertIn("++VER(Z038) REQ(TUFS110)", mcs)

    def test_delete_becomes_delete(self):
        dist = D.parse(_cfg(delete=["TUFS122"]), "V1R2M3")
        mcs = D.assemble_mcs(dist, ["X"], "p", "1.2.3")
        self.assertIn("++VER(Z038) DELETE(TUFS122)", mcs)

    def test_delete_and_prereq_share_the_ver(self):
        dist = D.parse(_cfg(prereq=["TUFS110"], delete=["TUFS122"]), "V1R2M3")
        mcs = D.assemble_mcs(dist, ["X"], "p", "1.2.3")
        self.assertIn("++VER(Z038) REQ(TUFS110) DELETE(TUFS122)", mcs)

    def test_a_long_ver_wraps_inside_the_limit(self):
        # mbt#403; the same cards as TestVerStatement in internal/dist
        ids = [f"TABC{i:03d}" for i in range(1, 13)]
        for prereq, delete, want in (
            ([], ids[:6], ["++VER(Z038) DELETE(" + ",".join(ids[:6]) + ")"]),
            ([], ids[:7], ["++VER(Z038) DELETE(" + ",".join(ids[:6]) + ",",
                           " " * 19 + "TABC007)"]),
            (["TXYZ100"], ids[:5],
             ["++VER(Z038) REQ(TXYZ100)",
              "      DELETE(" + ",".join(ids[:5]) + ")"]),
        ):
            dist = D.parse(_cfg(prereq=prereq, delete=delete), "V1R1M1")
            mcs = D.assemble_mcs(dist, ["X"], "p", "1.1.1")
            self.assertEqual(mcs.split("\n")[1:1 + len(want) + 1],
                             want + ["   /* p 1.1.1".ljust(65) + "*/"])

    def test_delete_rejects_a_malformed_id(self):
        with self.assertRaises(D.DistributionError):
            D.parse(_cfg(delete=["NOPE"]), "V1R2M3")

    def test_a_function_cannot_delete_itself(self):
        # A new level needs a new id; the id is what deletes the one before it.
        cfg = _cfg(delete=["TUFS110"])
        cfg["distribution"]["smp"]["fmid"] = "TUFS110"
        with self.assertRaises(D.DistributionError):
            D.parse(cfg, "V1R1M0")

    def test_long_module_list_wraps_inside_the_limit(self):
        many = [f"MOD{i:05d}" for i in range(40)]
        mcs = D.assemble_mcs(self.dist, many, "ufsd", "1.1.1")
        D.check_card_text(mcs, "wrapped")   # raises if any card is too long
        self.assertIn(")", mcs.split("SELECT MEMBER=(")[1])
        for m in many:
            self.assertIn(m, mcs)

    def test_nothing_starts_with_the_instream_delimiter(self):
        # A card starting with it would end the //SMPPTFIN DD DATA stream
        # mid-SYSMOD and the remainder would be read as JCL.
        for line in self.mcs.splitlines():
            self.assertFalse(line.startswith(D.INSTREAM_DELIMITER), line)


class ReceiveTest(unittest.TestCase):
    def setUp(self):
        self.dist = D.parse(_cfg(), "V1R1M1")
        self.plan = D.receive_plan(self.dist, {
            "UFSD.V1R1M1.UFSDLOAD": "ufsd-1.1.1-load.xmit",
            "UFSD.V1R1M1.SAMPLIB": "ufsd-1.1.1-samplib.xmit",
        })
        self.jcl = D.render_receive_steps(self.plan)

    def test_each_step_has_its_own_placeholder(self):
        # One shared placeholder would leave the operator guessing which line
        # means which file.
        placeholders = [ph for _s, _d, ph, _f in self.plan]
        self.assertEqual(len(placeholders), len(set(placeholders)))
        for ph in placeholders:
            self.assertTrue(ph.startswith(D.XMIT_EDIT_PREFIX), ph)

    def test_every_receive_carries_a_commented_volume_line(self):
        # MVS/CE wants a VOLUME on the RECEIVE, TK5 runs without; the line
        # ships as a TSO comment between INDSN and DATASET, so deleting it
        # cannot leave a dangling continuation.
        lines = self.jcl.splitlines()
        receives = [i for i, l in enumerate(lines) if "RECEIVE INDSN" in l]
        self.assertEqual(len(receives), len(self.plan))
        for i in receives:
            self.assertEqual(lines[i + 1],
                             "    /* VOLUME('CHANGE.ME') */ -")
            self.assertTrue(lines[i + 2].lstrip().startswith("DATASET("))

    def test_install_job_header_tells_the_operator_about_the_volume_line(self):
        # The commented VOLUME line is only usable if the header says what to
        # do with it, and names MVS/CE, where it is needed.
        tpl = (Path(__file__).parent.parent / "templates" / "jcl"
               / "smpinst.jcl.tpl").read_text(encoding="utf-8")
        header = tpl.split("WHAT THIS JOB DOES")[0]
        self.assertIn("MVS/CE", header)
        self.assertIn("VOLUME", header)
        self.assertIn("steps 3 and 4", header)

    def test_targets_are_deleted_before_they_are_received(self):
        # RECEIVE refuses to merge, so without the DELETE the job runs once.
        del_at = self.jcl.index("DELETE")
        recv_at = self.jcl.index("RECEIVE INDSN")
        self.assertLess(del_at, recv_at)
        self.assertIn("SET MAXCC=0", self.jcl)

    def test_the_smp_libraries_are_never_deleted(self):
        # F5: after an ACCEPT the DLIB holds the accepted copy, and the target
        # library holds the installed modules. Deleting either would leave the
        # inventory reporting an install that is no longer there.
        for dsn in self.dist.allocated_datasets():
            self.assertNotIn(f"DELETE {dsn}", self.jcl)

    def test_receive_names_its_own_target(self):
        # So the dataset lands where the rest of the job expects it, whatever
        # the XMIT's own restore name or the submitter's TSO prefix say.
        for _step, dsn, _ph, _f in self.plan:
            self.assertIn(f"DATASET('{dsn}')", self.jcl)

    def test_fits_on_a_card(self):
        D.check_card_text(self.jcl, "receive steps")


def _jobs(**smp):
    """The install and accept job (None when there is none) of a package
    built by mbtdist; no library, so no xmit370."""
    text = "\n".join(f"{k} = {v}" for k, v in {
        "fmid": '"TABC100"', "system": '"Z038"', "lklib": '"ABC.LKLIB"',
        "target": '"ABC.LINKLIB"', "distlib": '"ABC.AABCLOD"', **smp}.items())
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "project.toml").write_text(
            '[project]\nname = "abc"\nversion = "1.0.0"\n'
            f'[[module]]\nname = "ABCMOD"\n[distribution.smp]\n{text}\n')
        (root / "dist").mkdir()
        (root / "dist" / "abc-1.0.0-load.xmit").write_bytes(b"x")
        mbtdist.build(str(root / "project.toml"), str(root / "dist"),
                      str(root / "build"))
        with zipfile.ZipFile(root / "dist" / "abc-1.0.0-dist.zip") as z:
            jobs = {n.rsplit("-", 1)[1]: z.read(n).decode()
                    for n in z.namelist() if n.endswith(".jcl")}
    return jobs["inst.jcl"], jobs.get("accept.jcl")


def _prose(jcl):
    """The comment cards as one line of single blanks."""
    return " ".join(w for line in jcl.split("\n") if line.startswith("//*")
                    for w in line[3:].split())


class RestoreTextTest(unittest.TestCase):
    """With a delete list the APPLY may delete an earlier level, and SMP then
    refuses the RESTORE of this one (mbt#397)."""

    def test_with_delete_the_install_job_says_so_before_the_apply(self):
        inst, acc = _jobs(delete='["TABC090"]')
        head = _prose(inst.split("\n//APPLY   ")[0])
        for want in (
                "NO RESTORE AFTER AN UPGRADE -- READ BEFORE YOU SUBMIT",
                "If this install replaces an earlier release, SMP refuses a "
                "RESTORE of this one: RC 12 with HMA2452, even before the "
                "ACCEPT.",
                "take a copy of the libraries of the product and of the SMP "
                "data sets, together.",
                "After a first install a RESTORE works until the ACCEPT.",
                "SMP refuses that RESTORE (RC 12, HMA2452) if this install "
                "replaced an earlier release."):
            self.assertIn(want, head)
        self.assertIn("If you RESTORE it (a first install only), or never "
                      "ACCEPT it,", _prose(inst))
        self.assertIn("SMP refuses that RESTORE with RC 12 and HMA2452, even "
                      "before the ACCEPT.", _prose(acc))
        both = _prose(inst) + " " + _prose(acc)
        for unlimited in ("not accepted: a RESTORE can still take it",
                          "Until the ACCEPT a RESTORE", "without a way back"):
            self.assertNotIn(unlimited, both)

    def test_without_delete_the_texts_stay(self):
        inst, acc = _jobs()
        self.assertIn("a RESTORE can still take it out again.", _prose(inst))
        self.assertIn("If you RESTORE it, or never ACCEPT it,", _prose(inst))
        self.assertIn("//*   then submit the job again.\n//*\n", inst)
        self.assertIn("Until the ACCEPT a RESTORE can still take the function "
                      "out again.", _prose(acc))
        self.assertNotIn("HMA2452", inst + acc)

    def test_with_delete_and_without_an_accept(self):
        inst, acc = _jobs(delete='["TABC090"]', accept_fmid="false")
        self.assertIsNone(acc)
        head = _prose(inst.split("\n//APPLY   ")[0])
        self.assertIn("READ BEFORE YOU SUBMIT", head)
        note = head.split("READ BEFORE YOU SUBMIT")[1].split("WHAT THIS JOB DOES")[0]
        self.assertIn("RC 12 with HMA2452.", note)
        self.assertIn("After a first install a RESTORE works.", note)
        self.assertNotIn("ACCEPT", note)


class AcceptJobTest(unittest.TestCase):
    """ACCEPT is a job of its own; with prereq it bypasses REQ, in the ACCEPT
    only, and the CLEANUP behind it accepts the RC 4 that causes."""

    def _step(self, **kw):
        return D.render_accept_step(D.parse(_cfg(**kw), "V1R1M1"))

    def test_without_prereq_there_is_no_bypass(self):
        jcl = self._step()
        self.assertNotIn("BYPASS", jcl)
        self.assertIn("//ACCEPT  EXEC SMPAPP,COND=(0,NE,GUARD.HMASMP)\n", jcl)
        self.assertIn(" ACCEPT S(TUFS110) DIS(WRITE) .\n", jcl)
        self.assertEqual(D.bypass_note(D.parse(_cfg(), "V1R1M1")), "")

    def test_prereq_bypasses_req_once_for_every_id(self):
        for ids in (["MS00100"], ["MS00100", "ZP60017"],
                    ["MS00100", "ZP60017", "TNIP800", "ZP60099"]):
            dist = D.parse(_cfg(prereq=ids), "V1R1M1")
            jcl = D.render_accept_step(dist)
            self.assertEqual(jcl.count("BYPASS(REQ)"), 1)
            self.assertIn(" ACCEPT S(TUFS110) BYPASS(REQ) DIS(WRITE) .\n", jcl)
            note = D.bypass_note(dist)
            self.assertIn("HMA3590     --- <id> REQ BYPASSED", note)
            self.assertIn("RC 04", note)
            D.check_card_text(jcl + note, "accept job")

    def test_cleanup_condition(self):
        plain = D.parse(_cfg(), "V1R1M1")
        bypass = D.parse(_cfg(prereq=["MS00100"]), "V1R1M1")
        self.assertIn("COND=((0,NE,GUARD.HMASMP),(0,NE,ACCEPT.HMASMP))",
                      D.render_cleanup_step(plain, "ACCEPT.HMASMP"))
        self.assertIn("COND=((0,NE,GUARD.HMASMP),(4,LT,ACCEPT.HMASMP))",
                      D.render_cleanup_step(bypass, "ACCEPT.HMASMP"))
        # behind the APPLY (accept_fmid = false) prereq changes nothing
        self.assertIn("COND=(0,NE,APPLY.HMASMP)",
                      D.render_cleanup_step(bypass, "APPLY.HMASMP"))

    def test_guard_looks_for_the_fmid_in_the_cds(self):
        dist = D.parse(_cfg(), "V1R1M1")
        guard = D.render_guard_step(dist)
        self.assertIn("//GUARD   EXEC SMPAPP\n", guard)
        self.assertIn("\n LIST CDS SYSMOD(TUFS110) .\n", guard)
        self.assertIn("//NOTAPPL EXEC PGM=IDCAMS,COND=(4,NE,GUARD.HMASMP)\n",
                      guard)
        self.assertIn("\n  SET MAXCC=8\n", guard)
        D.check_card_text(guard, "guard step")

    def test_every_step_behind_the_guard_names_it(self):
        # A step whose COND names only a step that did not run is not held
        # back: a CLEANUP naming just the ACCEPT would scratch the staging
        # library of a SYSMOD the GUARD turned away.
        for prereq in ([], ["MS00100"]):
            dist = D.parse(_cfg(prereq=prereq), "V1R1M1")
            text = "\n".join([D.render_guard_step(dist),
                              D.render_accept_step(dist),
                              D.render_cleanup_step(dist, "ACCEPT.HMASMP")])
            text = text.replace("\n//             COND=", " COND=")
            execs = [l for l in text.splitlines()
                     if " EXEC " in l and not l.startswith("//*")]
            self.assertEqual(len(execs), 4)
            self.assertNotIn("COND", execs[0])
            for l in execs[1:]:
                self.assertIn("GUARD.HMASMP", l)

    def test_steps_name_every_step_before_them(self):
        # A COND naming a step that did not run is not made (mbt#99): behind
        # a RECV that ended 8 the APPLY and the CLEANUP must still stop.
        # A RECV bypassed behind a failed RECEIVE is not run either, so the
        # steps behind it name the last RECEIVE as well.
        dist = D.parse(_cfg(), "V1R1M1")
        before = D.pre_recv_gates("RECV1")
        self.assertEqual(
            D.cond_card("//APPLYCHK EXEC SMPAPP,COND=", (*before, D.RECV_GATE)),
            "//APPLYCHK EXEC SMPAPP,COND=((0,NE,RECV1),(0,NE,RECV.HMASMP))")
        self.assertEqual(
            D.cond_card("//APPLY   EXEC SMPAPP,COND=",
                        (*before, D.RECV_GATE, D.APPLYCHK_GATE)),
            "//APPLY   EXEC SMPAPP,COND=((0,NE,RECV1),(0,NE,RECV.HMASMP),\n"
            "//             (0,NE,APPLYCHK.HMASMP))")
        step = D.render_cleanup_step(
            dist, "APPLY.HMASMP", (D.APPLYCHK_GATE, D.RECV_GATE, *before))
        self.assertIn("//CLEANUP EXEC PGM=IDCAMS,COND=((0,NE,APPLY.HMASMP),\n"
                      "//             (0,NE,APPLYCHK.HMASMP),(0,NE,RECV.HMASMP),"
                      "(0,NE,RECV1))\n",
                      step)
        D.check_card_text(step, "cleanup")

    def test_cond_card_wraps_after_a_comma(self):
        # A card is read to column 71; JCL takes eight tests at most.
        tests = tuple(f"0,NE,STEP{i}.HMASMP" for i in range(1, 9))
        card = D.cond_card("//CLEANUP EXEC PGM=IDCAMS,COND=", tests)
        lines = card.splitlines()
        self.assertGreaterEqual(len(lines), 3)
        for i, l in enumerate(lines):
            self.assertLessEqual(len(l), D.MAX_CARD_COL, l)
            if i:
                self.assertTrue(l.startswith("//             ("), l)
            if i < len(lines) - 1:
                self.assertTrue(l.endswith(","), l)
        self.assertEqual(card.replace("\n//             ", ""),
                         "//CLEANUP EXEC PGM=IDCAMS,COND=" + D.cond_list(*tests))
        self.assertEqual(D.cond_card("//RECV    EXEC SMPREC,COND=", ("0,NE,RECV1",)),
                         "//RECV    EXEC SMPREC,COND=(0,NE,RECV1)")

    def test_allocation_looks_in_the_catalog_first(self):
        # mbt#96: allocating over a cataloged name ends RC 0 with NOT CATLGD 2.
        dist = D.parse(_cfg(), "V1R1M1")
        cards = D.render_catalog_check(dist).split("\n")
        for dsn in dist.allocated_datasets():
            i = cards.index(f"  LISTCAT ENTRIES({dsn})")
            self.assertEqual(cards[i + 1], "  IF LASTCC = 0 THEN SET MAXCC = 8")
        self.assertEqual(cards[-1], "  IF MAXCC = 4 THEN SET MAXCC = 0")

    def test_install_end_says_how_to_scratch_the_staging_library(self):
        dist = D.parse(_cfg(), "V1R1M1")
        end = D.render_install_end(dist, "p-1.1.1-accept.jcl")
        self.assertIn("p-1.1.1-accept.jcl", end)
        self.assertIn(f"//*     DELETE {dist.smp.lklib} NONVSAM SCRATCH PURGE", end)
        D.check_card_text(end, "install end")


class CleanupTest(unittest.TestCase):
    """The staging library is scratched once SMP has taken what it needs."""

    def setUp(self):
        self.dist = D.parse(_cfg(), "V1R1M1")
        self.jcl = D.render_cleanup_step(self.dist, "ACCEPT.HMASMP")

    def test_scratches_only_the_staging_library(self):
        self.assertIn(f"DELETE {self.dist.smp.lklib} ", self.jcl)
        self.assertEqual(self.jcl.count("DELETE"), 1)

    def test_never_touches_what_smp_installed_into(self):
        # F5: the target holds the installed modules and, after an ACCEPT, the
        # DLIB holds the accepted copy. Scratching either would leave the
        # inventory describing an install that is no longer there.
        for dsn in self.dist.allocated_datasets():
            self.assertNotIn(dsn, self.jcl)

    def test_runs_only_after_the_last_smp_step_succeeded(self):
        self.assertIn("(0,NE,ACCEPT.HMASMP))", self.jcl)
        # without an ACCEPT the APPLY is the last step that reads the library
        self.assertIn("COND=(0,NE,APPLY.HMASMP)",
                      D.render_cleanup_step(self.dist, "APPLY.HMASMP"))

    def test_refuses_to_scratch_an_install_target(self):
        # A descriptor where the staging library is also an SMP target would
        # be rejected at parse time; this is the second lock on the same door.
        bad = D.Distribution(smp=D.Smp(
            fmid="TUFS110", system="Z038",
            lklib="UFSD.V1R1M1.LINKLIB", target="UFSD.V1R1M1.LINKLIB",
            distlib="UFSD.V1R1M1.AUFSDLOD"))
        with self.assertRaises(D.DistributionError):
            D.render_cleanup_step(bad, "APPLY.HMASMP")

    def test_fits_on_a_card(self):
        D.check_card_text(self.jcl, "cleanup step")


class ApplyDDTest(unittest.TestCase):
    def setUp(self):
        self.dist = D.parse(_cfg(), "V1R1M1")
        self.dds = D.render_apply_dds(self.dist)

    def test_overrides_precede_additions(self):
        # F1/T9: an added DD before an overriding one makes the override stop
        # being an override -- silently, with the log still naming the ddname
        # we wanted.
        kinds = [ln.split(".")[1].split()[0] in D.SMPAPP_PROCEDURES["mvsce"]
                 for ln in self.dds.splitlines()]
        self.assertEqual(kinds, sorted(kinds, reverse=True),
                         f"overrides must come first:\n{self.dds}")

    def _dds(self, *roles, procedure=None):
        extra = {} if procedure is None else {"procedure": procedure}
        dist = D.parse(_cfg(target=f"UFSD.@VRM@.{roles[0]}",
                            lklib=f"UFSD.@VRM@.{roles[1]}",
                            distlib=f"UFSD.@VRM@.{roles[2]}", **extra),
                       "V1R1M1")
        return [ln.split(".")[1].split()[0]
                for ln in D.render_apply_dds(dist).splitlines()]

    def test_overrides_follow_the_procedure_order(self):
        # An override that is out of sequence is a second DD of the same name:
        # with distlib = ASAMPLIB behind LINKLIB, ACCEPT allocated both
        # SYS1.ASAMPLIB and ours, SMP used the procedure's, and IEBCOPY wrote
        # into IBM's library. SMPAPP on MVS/CE lists ASAMPLIB, LINKLIB, SAMPLIB.
        names = ["ASAMPLIB", "LINKLIB", "SAMPLIB"]
        for roles in itertools.permutations(names):
            with self.subTest(roles=roles):
                self.assertEqual(self._dds(*roles, procedure="mvsce"), names)

    def test_the_tk5_procedure_has_no_asamplib(self):
        # There ASAMPLIB is an addition, and so it goes last: put first, it
        # would turn LINKLIB and SAMPLIB into second DDs and SMP would write
        # into SYS1.LINKLIB and SYS1.SAMPLIB.
        names = ["LINKLIB", "SAMPLIB", "ASAMPLIB"]
        for roles in itertools.permutations(names):
            with self.subTest(roles=roles):
                self.assertEqual(self._dds(*roles, procedure="tk5"), names)

    def test_an_addition_still_follows_every_override(self):
        for procedure in D.SMPAPP_PROCEDURES:
            for roles in itertools.permutations(
                    ("SAMPLIB", "UFSDLOAD", "LINKLIB")):
                with self.subTest(procedure=procedure, roles=roles):
                    self.assertEqual(self._dds(*roles, procedure=procedure),
                                     ["LINKLIB", "SAMPLIB", "UFSDLOAD"])

    def test_the_same_in_both_procedures_needs_no_procedure(self):
        for roles in itertools.permutations(("SAMPLIB", "LINKLIB", "PARMLIB")):
            with self.subTest(roles=roles):
                self.assertEqual(self._dds(*roles),
                                 ["LINKLIB", "PARMLIB", "SAMPLIB"])

    def test_a_dd_that_depends_on_the_system_must_name_it(self):
        # ASAMPLIB with LINKLIB is right in one order on MVS/CE and in
        # another on TK5; picking one would be the silent failure.
        with self.assertRaises(D.DistributionError) as cm:
            self._dds("LINKLIB", "SAMPLIB", "ASAMPLIB")
        self.assertIn("procedure", str(cm.exception))

    def test_an_unknown_procedure_is_refused(self):
        with self.assertRaises(D.DistributionError):
            self._dds("LINKLIB", "UFSDLOAD", "AUFSDLOD", procedure="vm370")

    def test_procedure_orders_have_no_duplicates(self):
        for name, order in D.SMPAPP_PROCEDURES.items():
            with self.subTest(procedure=name):
                self.assertEqual(len(order), len(set(order)))

    def test_any_dlib_of_the_procedure_is_an_override(self):
        # The DLIB DDs the MVS/CE procedure carries are not only the ones in
        # a short list: AMACLIB, APROCLIB and the AOS libraries are DDs of it
        # as well.
        self.assertEqual(
            self._dds("LINKLIB", "UFSDLOAD", "AMACLIB", procedure="mvsce"),
            ["AMACLIB", "LINKLIB", "UFSDLOAD"])

    def test_every_dd_is_qualified_with_the_proc_step(self):
        for line in self.dds.splitlines():
            self.assertTrue(line.startswith(f"//{D.SMP_PROC_STEP}."), line)

    def test_covers_exactly_the_three_libraries_smp_touches(self):
        for dsn in (self.dist.smp.target, self.dist.smp.lklib,
                    self.dist.smp.distlib):
            self.assertIn(dsn, self.dds)
        # the sample library is none of SMP's business
        self.assertNotIn(self.dist.libraries[0].target, self.dds)


class AllocDDTest(unittest.TestCase):
    def setUp(self):
        self.jcl = D.render_alloc_dds(D.parse(_cfg(), "V1R1M1"))

    def test_never_scratches_and_allocates_in_cylinders(self):
        # F5: after an ACCEPT the DLIB holds the accepted copy -- a re-run
        # that scratched it would leave the inventory lying. (The DELETE in
        # DISP= is the abnormal disposition, not an IDCAMS DELETE.)
        # F8: a track primary hits the 16-extent limit as an SB37.
        self.assertNotIn("SCRATCH", self.jcl)
        self.assertNotIn("IDCAMS", self.jcl)
        self.assertIn("DISP=(NEW,CATLG,DELETE)", self.jcl)
        self.assertIn("SPACE=(CYL,", self.jcl)
        self.assertNotIn("SPACE=(TRK,", self.jcl)

    def test_allocates_load_libraries(self):
        self.assertEqual(self.jcl.count("RECFM=U,BLKSIZE=15040"), 2)

    def test_fits_on_a_card(self):
        D.check_card_text(self.jcl, "alloc DDs")

    def test_every_library_names_its_volume(self):
        self.assertEqual(self.jcl.count("UNIT=SYSDA,VOL=SER=&TGTVOL,"), 1)
        self.assertEqual(self.jcl.count("UNIT=SYSDA,VOL=SER=&DLBVOL,"), 1)
        self.assertEqual(self.jcl.count("UNIT=SYSDA"), 2)

    def test_volume_defaults_are_the_mvsce_ones(self):
        smp = D.parse(_cfg(), "V1R1M1").smp
        self.assertEqual((smp.target_volume, smp.dlib_volume),
                         ("MVSRES", "SMP000"))

    def test_volume_override_is_uppercased(self):
        cfg = _cfg()
        cfg["distribution"]["smp"]["target_volume"] = "tk5res"
        cfg["distribution"]["smp"]["dlib_volume"] = "TK5DLB"
        smp = D.parse(cfg, "V1R1M1").smp
        self.assertEqual((smp.target_volume, smp.dlib_volume),
                         ("TK5RES", "TK5DLB"))

    def test_bad_volume_serial_is_refused(self):
        for bad in ("", "TOOLONG1", "TK 5", "tk5.res"):
            cfg = _cfg()
            cfg["distribution"]["smp"]["dlib_volume"] = bad
            with self.assertRaises(D.DistributionError):
                D.parse(cfg, "V1R1M1")


if __name__ == "__main__":
    unittest.main()

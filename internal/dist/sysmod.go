package dist

import (
	"fmt"
	"regexp"
	"sort"
	"strings"
)

func ljust(s string, n int) string {
	if len(s) >= n {
		return s
	}
	return s + strings.Repeat(" ", n-len(s))
}

// copyStep is the IEBCOPY step of the JCLIN: a copy, not a link edit, so SMP
// copies the finished module instead of re-binding it.
func copyStep(step, distlibDD, distlibDSN, targetDD, targetDSN string, members []string) []string {
	lines := []string{
		fmt.Sprintf("//%s EXEC PGM=IEBCOPY", ljust(step, 8)),
		fmt.Sprintf("//%s DD  DISP=SHR,DSN=%s", ljust(distlibDD, 8), distlibDSN),
		fmt.Sprintf("//%s DD  DISP=SHR,DSN=%s", ljust(targetDD, 8), targetDSN),
		"//SYSIN    DD  *",
		fmt.Sprintf("  COPY INDD=%s,OUTDD=%s", distlibDD, targetDD),
	}
	lines = append(lines, selectMemberCards(members)...)
	return append(lines, "/*")
}

// selectMemberCards: SELECT MEMBER=(...), wrapped below column 71.
func selectMemberCards(members []string) []string {
	head := "  SELECT MEMBER=("
	var lines []string
	cur := head
	for i, m := range members {
		piece := m + ","
		if i == len(members)-1 {
			piece = m + ")"
		}
		if len(cur)+len(piece) > maxCardCol-1 {
			lines = append(lines, cur)
			cur = strings.Repeat(" ", len(head)) + piece
		} else {
			cur += piece
		}
	}
	return append(lines, cur)
}

// modStatement: ++MOD for one load module, TALIAS on a card of its own.
func modStatement(mod, lklibDD, distlibDD string, aliases []string) ([]string, error) {
	head := fmt.Sprintf("++MOD(%s) LKLIB(%s) DISTLIB(%s)", mod, lklibDD, distlibDD)
	if len(aliases) == 0 {
		return []string{head + " ."}, nil
	}
	talias := fmt.Sprintf("      TALIAS(%s) .", strings.Join(aliases, ","))
	if len(talias) > maxCardCol {
		return nil, errf("module %s: TALIAS(%s) does not fit on one card (%d columns, limit %d); splitting it over several cards has not been measured (mbt#112)", mod, strings.Join(aliases, ","), len(talias), maxCardCol)
	}
	return []string{head, talias}, nil
}

// verStatement: the ++VER without its closing period, which follows the
// comment cards. It is one card as long as it fits. An operand that would run
// past column 71 continues on further cards, and DELETE starts a card of its
// own when it does not fit behind the REQ.
func verStatement(smp SMP) []string {
	lines := []string{fmt.Sprintf("++VER(%s)", smp.System)}
	operand := func(name string, ids []string, first bool) {
		if len(ids) == 0 {
			return
		}
		last := len(lines) - 1
		head := lines[last] + " " + name + "("
		if card := head + strings.Join(ids, ",") + ")"; len(card) <= maxCardCol {
			lines[last] = card
			return
		}
		if first {
			lines = wrapNames(head, ids)
		} else {
			lines = append(lines, wrapNames("      "+name+"(", ids)...)
		}
	}
	operand("REQ", smp.Prereq, true)
	operand("DELETE", smp.Delete, len(smp.Prereq) == 0)
	return lines
}

// AssembleMCS builds the SYSMOD as card images.
func AssembleMCS(d *Distribution, modules []string, product, version string, aliases map[string][]string) (string, error) {
	smp := d.SMP
	out := []string{fmt.Sprintf("++FUNCTION(%s) .", smp.FMID)}
	end := " ."
	if len(d.Systems) > 0 {
		end = ""
	}
	out = append(out, verStatement(smp)...)
	out = append(out,
		ljust(fmt.Sprintf("   /* %s %s", product, version), 65)+"*/",
		ljust("   /* Load modules are copied from the LKLIB, not re-bound.", 65)+"*/"+end,
	)
	for _, s := range d.Systems {
		out = append(out, ljust(fmt.Sprintf("   /* %s is assembled at install, linked into %s.", s.Name, s.Syslib), 65)+"*/ .")
	}
	out = append(out, elementStatements(d)...)
	out = append(out,
		"++JCLIN .",
		fmt.Sprintf("//%s JOB 1,'%s JCLIN',MSGLEVEL=1,CLASS=A", smp.FMID, upperCut(product, 20)))
	out = append(out, copyStep("COPYLOAD", d.dd(smp.DistLib), smp.DistLib, d.dd(smp.Target), smp.Target, modules)...)
	for _, s := range d.Systems {
		out = append(out, linkStep(s)...)
	}
	for _, m := range modules {
		lines, err := modStatement(m, d.dd(smp.LKLib), d.dd(smp.DistLib), aliases[m])
		if err != nil {
			return "", err
		}
		out = append(out, lines...)
	}
	// last: the install job appends the object deck right behind this card
	for _, s := range d.Systems {
		out = append(out, fmt.Sprintf("++MOD(%s) DISTLIB(%s) .", s.Name, s.Distlib))
	}
	text := strings.Join(out, "\n") + "\n"
	if err := checkCardText(text, "generated SYSMOD "+smp.FMID); err != nil {
		return "", err
	}
	for n, line := range out {
		if strings.HasPrefix(line, instreamDelimiter) {
			return "", errf("generated SYSMOD %s: line %d starts with '%s', which terminates the //SMPPTFIN DD DATA stream carrying it -- the rest of the SYSMOD would be read as JCL:\n    %s", smp.FMID, n+1, instreamDelimiter, line)
		}
	}
	return text, nil
}

// upperCut: Python's s.upper()[:n] on ASCII.
func upperCut(s string, n int) string {
	s = strings.ToUpper(s)
	if len(s) > n {
		return s[:n]
	}
	return s
}

// procedureNames are the keys of smpappProcedures, sorted.
func procedureNames() []string {
	var out []string
	for n := range smpappProcedures {
		out = append(out, n)
	}
	sort.Strings(out)
	return out
}

// arrangeApplyDDs: the DDs the procedure has first, in the procedure's order,
// then the additions -- the only order in which an override is an override.
// The libraries of the elements follow the SYSMOD's own, then one TXLIB card
// per element: APPLY and ACCEPT read an element from its TXLIB again
// (HMA2832 DDCARD MISSING otherwise).
func arrangeApplyDDs(d *Distribution, order []string) []string {
	pos := map[string]int{}
	for i, n := range order {
		pos[n] = i
	}
	type dd struct {
		pos  int
		line string
	}
	var over []dd
	var add []string
	type card struct{ name, dsn string }
	var cards []card
	// the system libraries a procedure lacks, ahead of the product's own: an
	// override on one system (AOST4 on MVS/CE), an addition on the other
	for _, dd := range systemDDs(d) {
		cards = append(cards, card{dd, sysDSN(dd)})
	}
	for _, dsn := range d.applyLibraries() {
		cards = append(cards, card{d.dd(dsn), dsn})
	}
	// the deleted level's libraries: a card of the old name and data set, or
	// the DELETE resolves the name in the procedure (LINKLIB is SYS1.LINKLIB)
	for _, o := range d.SMP.Predecessor {
		cards = append(cards, card{o.DD, o.DSN})
	}
	have := map[card]bool{}
	for _, c := range cards {
		if have[c] {
			continue
		}
		have[c] = true
		name, dsn := c.name, c.dsn
		line := fmt.Sprintf("//%s.%s DD  DISP=SHR,DSN=%s", smpProcStep, ljust(name, 8), dsn)
		if p, ok := pos[name]; ok {
			over = append(over, dd{p, line})
		} else {
			add = append(add, line)
		}
	}
	sort.SliceStable(over, func(i, j int) bool { return over[i].pos < over[j].pos })
	add = append(add, txCards(d, smpProcStep+".")...)
	lines := make([]string, 0, len(over)+len(add))
	for _, o := range over {
		lines = append(lines, o.line)
	}
	return append(lines, add...)
}

// applyDDs: the block for the procedure the descriptor names. Without one it
// is arranged for every known procedure and used if they agree; if they do
// not (a DD one procedure has and the other lacks, such as ASAMPLIB), no block
// is right for both systems and guessing is the silent failure.
func applyDDs(d *Distribution) ([]string, error) {
	if d.SMP.Procedure != "" {
		return arrangeApplyDDs(d, smpappProcedures[d.SMP.Procedure]), nil
	}
	var first []string
	for i, name := range procedureNames() {
		lines := arrangeApplyDDs(d, smpappProcedures[name])
		if i > 0 && strings.Join(lines, "\n") != strings.Join(first, "\n") {
			return nil, errf("[distribution.smp]: the DD overrides of the SMPAPP step depend on the system: the %s procedures list different DDs, and the right order of %s is not the same on both. Set `procedure` (%s) to the system the package installs on.",
				"MVS/CE and TK5", strings.Join(ddNames(d), ", "), strings.Join(procedureNames(), ", "))
		}
		first = lines
	}
	return first, nil
}

// ddNames are the ddnames of the libraries the APPLY step names, sorted.
func ddNames(d *Distribution) []string {
	var names []string
	for _, dsn := range d.applyLibraries() {
		names = append(names, d.dd(dsn))
	}
	for _, o := range d.SMP.Predecessor {
		names = append(names, o.DD)
	}
	names = append(names, systemDDs(d)...)
	sort.Strings(names)
	return names
}

// renderApplyDDs: the block of applyDDs. The descriptor parser has already
// refused one that has none.
func renderApplyDDs(d *Distribution) string {
	lines, err := applyDDs(d)
	if err != nil {
		panic(err)
	}
	return strings.Join(lines, "\n")
}

// allocDCB: the DCB and space of one allocated library. SMP's own libraries
// hold load modules; the element libraries are fixed 80, sized for their
// content, and the same for the target and the distribution copy.
func allocDCB(d *Distribution, dsn string) (space, dcb string) {
	for _, l := range d.delivered() {
		if dsn == l.Target || dsn == l.DistLib {
			p, s, dir := l.elementSpace()
			return fmt.Sprintf("SPACE=(CYL,(%d,%d,%d))", p, s, dir),
				fmt.Sprintf("DCB=(DSORG=PO,RECFM=%s,LRECL=%d,BLKSIZE=%d)", elemRecfm, elemLrecl, elemBlksize)
		}
	}
	return "SPACE=(CYL,(5,2,20))", "DCB=(DSORG=PO,RECFM=U,BLKSIZE=15040)"
}

// volSymbol: the symbolic of the allocation job's PROC that names the volume
// of an allocated library, DLBVOL for a distribution library and TGTVOL for a
// target library.
func volSymbol(d *Distribution, dsn string) string {
	if dsn == d.SMP.DistLib {
		return "&DLBVOL"
	}
	for _, l := range d.delivered() {
		if dsn == l.DistLib {
			return "&DLBVOL"
		}
	}
	return "&TGTVOL"
}

// renderAllocDDs: NEW,CATLG,DELETE in cylinders, no DELETE step anywhere. Every
// library is on a volume of its own symbolic, never wherever SYSDA picks.
func renderAllocDDs(d *Distribution) string {
	var lines []string
	for _, dsn := range d.allocated() {
		space, dcb := allocDCB(d, dsn)
		lines = append(lines,
			fmt.Sprintf("//%s DD  DSN=%s,DISP=(NEW,CATLG,DELETE),", ljust(d.dd(dsn), 8), dsn),
			"//            UNIT=SYSDA,VOL=SER="+volSymbol(d, dsn)+","+space+",",
			"//            "+dcb)
	}
	return strings.Join(lines, "\n")
}

// renderCatalogCheck: the SYSIN of the CHECK step. Allocating over a name the
// catalog already has ends RC 0 with NOT CATLGD 2 and an uncataloged duplicate
// on another volume, so the job looks first. LISTCAT ends 0 for a name it
// finds and 4 for one it does not; any name found raises MAXCC to 8, and a
// MAXCC of 4 at the end means none was found.
func renderCatalogCheck(d *Distribution) string {
	var lines []string
	for _, dsn := range d.allocated() {
		lines = append(lines,
			"  LISTCAT ENTRIES("+dsn+")",
			"  IF LASTCC = 0 THEN SET MAXCC = 8")
	}
	lines = append(lines, "  IF MAXCC = 4 THEN SET MAXCC = 0")
	return strings.Join(lines, "\n")
}

// renderAllocJob: the allocation job, its PROC defaulting TGTVOL and DLBVOL to
// the volumes of the descriptor.
func renderAllocJob(d *Distribution, jobcard, name, ver, instJob string) (string, error) {
	return render("smpalloc.jcl.tpl", map[string]string{
		"JOBCARD": jobcard, "PRODUCT": name, "VERSION": ver, "FMID": d.SMP.FMID,
		"INSTALL_JOB": instJob, "ALLOC_DDS": renderAllocDDs(d),
		"CHECK_CARDS": renderCatalogCheck(d),
		"TGTVOL":      d.SMP.TargetVolume, "DLBVOL": d.SMP.DlibVolume,
	})
}

type recv struct{ step, dsn, placeholder, file string }

func receivePlan(d *Distribution, files map[string]string) []recv {
	var plan []recv
	for i, dsn := range d.received() {
		f, ok := files[dsn]
		if !ok {
			f = "?"
		}
		plan = append(plan, recv{fmt.Sprintf("RECV%d", i+1), dsn, xmitEditPrefix + "." + d.dd(dsn), f})
	}
	return plan
}

func renderReceiveSteps(plan []recv) string {
	lines := []string{
		"//* The RECEIVE targets are deleted first: TSO RECEIVE refuses to",
		"//* merge into an existing dataset, so without this the job would",
		"//* run exactly once. SET MAXCC=0 keeps a first run, where none of",
		"//* them exists yet, from failing on the DELETEs.",
		"//*",
		"//DELOLD  EXEC PGM=IDCAMS",
		"//SYSPRINT DD  SYSOUT=*",
		"//SYSIN    DD  *",
	}
	for _, r := range plan {
		lines = append(lines, fmt.Sprintf("  DELETE %s NONVSAM SCRATCH PURGE", r.dsn))
	}
	lines = append(lines, "  SET MAXCC=0", "/*")
	for _, r := range plan {
		lines = append(lines,
			"//*",
			"//* "+r.file,
			"//*   -> "+r.dsn,
			fmt.Sprintf("//%s EXEC PGM=IKJEFT01,DYNAMNBR=20", ljust(r.step, 7)),
			"//SYSTSPRT DD  SYSOUT=*",
			"//SYSTSIN  DD  *",
			fmt.Sprintf("  RECEIVE INDSN('%s') -", r.placeholder),
			"    /* VOLUME('"+xmitEditPrefix+"') */ -",
			fmt.Sprintf("    DATASET('%s')", r.dsn),
			"/*")
	}
	return strings.Join(lines, "\n")
}

// acceptGuardCond: the COND of the steps behind the GUARD of the accept job.
// The GUARD ends 0 when the SYSMOD is in the CDS and 4 when it is not; a step
// whose COND names only a bypassed step is not held back, so every step
// behind the GUARD names the GUARD itself.
const acceptGuardCond = "(0,NE,GUARD.HMASMP)"

// renderGuardStep: the first step of the accept job. The CDS entry of a
// SYSMOD is made by the APPLY and taken out again by a RESTORE, so LIST ends
// 0 exactly while the SYSMOD is applied. NOTAPPL turns the 4 into a failed
// job with a message, because a bare 4 is also how a good run with prereq ends.
func renderGuardStep(d *Distribution) string {
	return strings.Join([]string{
		"//*",
		"//* ---- GUARD: is " + d.SMP.FMID + " applied? " + strings.Repeat("-", 38-len(d.SMP.FMID)),
		"//* SMP lists the SYSMOD from the target zone. The APPLY enters it",
		"//* there and a RESTORE takes it out again. LIST ends 0 when it is",
		"//* there and 4 when it is not. Only 0 goes on to the ACCEPT.",
		"//*",
		"//GUARD   EXEC SMPAPP",
		"//SMPCNTL  DD  *",
		fmt.Sprintf(" LIST CDS SYSMOD(%s) .", d.SMP.FMID),
		"/*",
		"//*",
		"//* Reached only when the SYSMOD is not applied: the job fails here,",
		"//* and the ACCEPT and the CLEANUP do not run.",
		"//*",
		"//NOTAPPL EXEC PGM=IDCAMS,COND=(4,NE,GUARD.HMASMP)",
		"//SYSPRINT DD  SYSOUT=*",
		"//SYSIN    DD  *",
		fmt.Sprintf("  /* %s IS NOT APPLIED: NOTHING ACCEPTED, NOTHING SCRATCHED */", d.SMP.FMID),
		"  SET MAXCC=8",
		"/*",
	}, "\n")
}

// renderAcceptStep: the ACCEPT of the accept job. With a prerequisite
// (prereq) it carries BYPASS(REQ): APPLY checks a requisite against the CDS,
// ACCEPT against the ACDS, and a prerequisite that is applied but can never
// be accepted (a usermod whose own requisite is not accepted) would make the
// ACCEPT end RC 12 for good. It covers this one ACCEPT S(<FMID>) only; APPLY
// CHECK and APPLY, in the install job, keep checking.
func renderAcceptStep(d *Distribution) string {
	bypass := ""
	if len(d.SMP.Prereq) > 0 {
		bypass = " BYPASS(REQ)"
	}
	return "//*\n" +
		"//* ---- ACCEPT -------------------------------------------------------\n" +
		"//* Accepting the FMID once fills the distribution library, so a\n" +
		"//* later RESTORE has a previous level to go back to. Without it\n" +
		"//* a RESTORE would DELETE the module instead of reverting it.\n" +
		"//* Service (PTFs) is deliberately never accepted.\n" +
		"//*\n" +
		"//ACCEPT  EXEC SMPAPP,COND=" + acceptGuardCond + "\n" +
		renderApplyDDs(d) + "\n" +
		"//SMPCNTL  DD  *\n" +
		fmt.Sprintf(" ACCEPT S(%s)%s DIS(WRITE) .\n", d.SMP.FMID, bypass) +
		"/*"
}

// bypassNote: the part of the accept job's header that says why the ACCEPT
// bypasses REQ and what the expected end is; empty without prereq. It
// follows a "//*" card, hence the leading newline.
func bypassNote(d *Distribution) string {
	if len(d.SMP.Prereq) == 0 {
		return ""
	}
	return "\n//* BYPASS(REQ) ON THE ACCEPT\n" +
		"//*   This SYSMOD names a prerequisite (++VER ... REQ). APPLY checked\n" +
		"//*   it against the CDS and still does. ACCEPT checks a requisite\n" +
		"//*   again, against the ACDS, and a prerequisite that is applied but\n" +
		"//*   cannot be accepted (a usermod whose own requisite is not\n" +
		"//*   accepted) would fail this step for good. So the ACCEPT bypasses\n" +
		"//*   REQ, for this one SYSMOD only.\n" +
		"//*   The expected end of this job is RC 04, with the message\n" +
		"//*     HMA3590     --- <id> REQ BYPASSED\n" +
		"//*   for each prerequisite."
}

// renderAcceptJob: the job that accepts the FMID and then scratches the
// staging libraries SMP read it from.
func renderAcceptJob(d *Distribution, jobcard, name, ver, instJob string) (string, error) {
	cleanup, err := renderCleanupStep(d, "ACCEPT.HMASMP")
	if err != nil {
		return "", err
	}
	what := stagingWord(d)
	return render("smpaccept.jcl.tpl", map[string]string{
		"JOBCARD": jobcard, "PRODUCT": name, "VERSION": ver, "FMID": d.SMP.FMID,
		"INSTALL_JOB": instJob, "STAGING": what, "BYPASS_NOTE": bypassNote(d) + systemAcceptNote(d),
		"RESTORE_TEXT": acceptRestoreText(d),
		"GUARD_STEP":   renderGuardStep(d), "ACCEPT_STEP": renderAcceptStep(d), "CLEANUP_STEP": cleanup,
	})
}

func stagingWord(d *Distribution) string {
	if len(d.delivered()) > 0 {
		return "libraries"
	}
	return "library"
}

// stagingDeletes: the DELETE statements that remove the staging libraries.
func stagingDeletes(d *Distribution) []string {
	dels := []string{fmt.Sprintf("DELETE %s NONVSAM SCRATCH PURGE", d.SMP.LKLib)}
	for _, l := range d.delivered() {
		dels = append(dels, fmt.Sprintf("DELETE %s NONVSAM SCRATCH PURGE", l.Stage))
	}
	return dels
}

// SMP refuses to RESTORE a function whose APPLY deleted another SYSMOD (RC 12,
// HMA2452), before the ACCEPT as well (mbt#397). Only a package with a delete
// list can do that, and only on a system that had one of the named levels, so
// the texts below are conditions; without delete they stay as they were.

// noRestoreNote: the warning in the header of the install job, before the
// APPLY; empty without delete. It follows a "//*" card, hence the leading
// newline.
func noRestoreNote(d *Distribution) string {
	if len(d.SMP.Delete) == 0 {
		return ""
	}
	note := "\n//*\n" +
		"//* NO RESTORE AFTER AN UPGRADE -- READ BEFORE YOU SUBMIT\n" +
		"//*   If this install replaces an earlier release, SMP refuses a\n"
	if !d.SMP.AcceptFMID {
		return note +
			"//*   RESTORE of this one: RC 12 with HMA2452. Before you submit this\n" +
			"//*   job, take a copy of the libraries of the product and of the SMP\n" +
			"//*   data sets, together.\n" +
			"//*   After a first install a RESTORE works."
	}
	return note +
		"//*   RESTORE of this one: RC 12 with HMA2452, even before the\n" +
		"//*   ACCEPT. Before you submit this job, take a copy of the\n" +
		"//*   libraries of the product and of the SMP data sets, together.\n" +
		"//*   After a first install a RESTORE works until the ACCEPT."
}

// rerunNote: the limit of the RESTORE named under SUBMITTED AGAIN.
func rerunNote(d *Distribution) string {
	if len(d.SMP.Delete) == 0 {
		return ""
	}
	return " SMP refuses that RESTORE (RC 12,\n" +
		"//*   HMA2452) if this install replaced an earlier release."
}

// acceptRestoreText: what the header of the accept job says about the RESTORE
// that the ACCEPT gives up.
func acceptRestoreText(d *Distribution) string {
	if len(d.SMP.Delete) == 0 {
		return "//*   Until the ACCEPT a RESTORE can still take the function out\n" +
			"//*   again. ACCEPT is the point without a way back, so the decision\n" +
			"//*   is yours and the install job does not make it for you."
	}
	return "//*   After a first install a RESTORE can still take the function\n" +
		"//*   out again until the ACCEPT. If this install replaced an\n" +
		"//*   earlier release, SMP refuses that RESTORE with RC 12 and\n" +
		"//*   HMA2452, even before the ACCEPT. The ACCEPT cannot be undone,\n" +
		"//*   so the decision is yours and the install job does not make it\n" +
		"//*   for you."
}

// renderInstallEnd: the end of the install job when the ACCEPT is a job of
// its own. It says what to do next and how to remove the staging libraries
// for someone who never accepts.
func renderInstallEnd(d *Distribution, acceptJob string) string {
	w, stay := stagingWord(d), "stays"
	if w == "libraries" {
		stay = "stay"
	}
	applied := []string{
		"//* The function is APPLIED, not accepted: a RESTORE can still take it",
		"//* out again. Try the product. When you want to keep this level,",
	}
	final := "//* ACCEPT is the point without a way back, so the decision is yours."
	never := []string{
		"//* If you RESTORE it, or never ACCEPT it, scratch the staging",
		"//* " + w + " yourself, with IDCAMS:",
	}
	if len(d.SMP.Delete) > 0 {
		applied = []string{
			"//* The function is APPLIED, not accepted. After a first install a",
			"//* RESTORE can still take it out again. If this install replaced an",
			"//* earlier release, SMP refuses the RESTORE: RC 12 with HMA2452.",
			"//* Try the product. When you want to keep this level,",
		}
		final = "//* The ACCEPT cannot be undone, so the decision is yours."
		never = []string{
			"//* If you RESTORE it (a first install only), or never ACCEPT it,",
			"//* scratch the staging " + w + " yourself, with IDCAMS:",
		}
	}
	lines := []string{
		"//*",
		"//* ---- WHAT NEXT ----------------------------------------------------",
	}
	lines = append(lines, applied...)
	lines = append(lines,
		"//* submit",
		"//*     "+acceptJob,
		final,
		"//* That job scratches the staging "+w+", which "+stay+" until then.",
		"//*")
	lines = append(lines, never...)
	for _, dl := range stagingDeletes(d) {
		lines = append(lines, "//*     "+dl)
	}
	return strings.Join(lines, "\n")
}

// recvGate is the COND test that holds every step behind the SMP RECV back. A
// COND naming a step that did not run is not made, so each step names all the
// steps before it, not only the one directly in front.
const recvGate = "0,NE,RECV.HMASMP"

// applyCheckGate: the COND test on the APPLYCHK, which ends 4 by design with a
// library of ++SRC elements (HMA4441).
func applyCheckGate(d *Distribution) string {
	if d.hasSRC() {
		return "4,LT,APPLYCHK.HMASMP"
	}
	return "0,NE,APPLYCHK.HMASMP"
}

// condList: the COND parameter for one or more tests, each "rc,op,step".
func condList(tests ...string) string {
	if len(tests) == 1 {
		return "(" + tests[0] + ")"
	}
	return "((" + strings.Join(tests, "),(") + "))"
}

// preRecvGates: the COND tests on the steps before the SMP RECV that can
// bypass it, in job order: the last TSO RECEIVE and, with a module shipped
// as source, the two steps that write the SYSMOD and assemble the module.
// The RECV names them; so does every SMP step behind the RECV, because a
// COND test against a step that was bypassed is not made, and a step naming
// only the RECV would run behind a skipped one (mbt#380: an ASSEM that ended
// 8 bypassed the RECV, and the APPLY re-applied the SYSMOD of an earlier run).
// The RECEIVEs before the last are not named: JCL takes eight tests on a
// COND at most, and a package may ship six libraries. They are covered all
// the same: DELOLD scratches every staging library first, so the APPLYCHK
// of a run in which one of them failed has no data set to allocate under
// that library's DD and ends the job there.
func preRecvGates(d *Distribution, lastRecv string) []string {
	gates := []string{"0,NE," + lastRecv}
	if len(d.Systems) > 0 {
		gates = append(gates, "0,NE,"+generStep, "0,NE,"+assemStep)
	}
	return gates
}

// condCard: the EXEC card of a step with its COND tests, each "rc,op,step".
// A card is read to column 71, so the tests that do not fit continue on the
// next card, from column 16, as many on each as fit.
func condCard(head string, tests []string) string {
	if len(tests) == 1 {
		return head + condList(tests...)
	}
	const cont = "//             "
	var cards []string
	line, onCard := head+"(", 0
	for i, t := range tests {
		item := "(" + t + "),"
		if i == len(tests)-1 {
			item = "(" + t + "))"
		}
		if onCard > 0 && len(line)+len(item) > maxCardCol {
			cards = append(cards, line)
			line, onCard = cont, 0
		}
		line += item
		onCard++
	}
	return strings.Join(append(cards, line), "\n")
}

// reversed: the tests of a CLEANUP go from the step right before it back
// to the first one.
func reversed(s []string) []string {
	out := make([]string, len(s))
	for i, v := range s {
		out[len(s)-1-i] = v
	}
	return out
}

// renderCleanupStep: gates are further tests (steps before `after`) that also
// bypass the CLEANUP, for the case that `after` itself did not run.
func renderCleanupStep(d *Distribution, after string, gates ...string) (string, error) {
	for _, a := range d.allocated() {
		if a == d.SMP.LKLib {
			return "", errf("refusing to generate a cleanup step for %s: it is one of the libraries SMP installs into", d.SMP.LKLib)
		}
	}
	cond := "0,NE"
	// RC 4 is how a step ends with a ++SRC (HMA4441) and, on the ACCEPT with
	// prereq, by design (REQ BYPASSED). With a system module the APPLY and
	// the ACCEPT end 4 as well, every time: the module is not in its library
	// yet, new or taken out by the DELETE -- the APPLY's link edit ends 8 on
	// IEW0342 (HMA2391), the ACCEPT reports HMA2471 BLDL FAILED (measured
	// on TK5 and MVS/CE).
	if d.hasSRC() || len(d.Systems) > 0 || (after == "ACCEPT.HMASMP" && len(d.SMP.Prereq) > 0) {
		cond = "4,LT"
	}
	exec := condCard("//CLEANUP EXEC PGM=IDCAMS,COND=", append([]string{cond + "," + after}, gates...))
	if after == "ACCEPT.HMASMP" {
		exec = "//CLEANUP EXEC PGM=IDCAMS,\n" +
			fmt.Sprintf("//             COND=(%s,(%s,%s))", acceptGuardCond, cond, after)
	}
	lines := []string{
		"//*",
		"//* ---- remove the staging library -----------------------------------",
		"//* Only reached when everything above worked. Comment the step out",
		"//* if you would rather keep the shipped modules on the system.",
		"//*",
		exec,
		"//SYSPRINT DD  SYSOUT=*",
		"//SYSIN    DD  *",
	}
	for _, dl := range stagingDeletes(d) {
		lines = append(lines, "  "+dl)
	}
	lines = append(lines, "/*", "//")
	return strings.Join(lines, "\n"), nil
}

var notQualifier = regexp.MustCompile(`[^A-Z0-9@#$]`)

// jobName: the product as a qualifier cut so the 3-character suffix survives
// the 8-character limit (#130).
func jobName(product, suffix string) string {
	q := notQualifier.ReplaceAllString(strings.ToUpper(product), "")
	if len(q) > 8 {
		q = q[:8]
	}
	if n := 8 - len(suffix); len(q) > n {
		q = q[:n]
	}
	return q + strings.ToUpper(suffix)
}

// jobcard for a job the operator submits; MSGCLASS=H so a failed install
// stays findable.
func jobcard(jobname, programmer string) (string, error) {
	jn := strings.ToUpper(jobname)
	if len(jn) > 8 {
		jn = jn[:8]
	}
	if len(programmer) > maxProgrammerName {
		return "", errf("job card programmer name '%s' is %d characters; more than %d is IEF642I EXCESSIVE PARAMETER LENGTH and the job never runs", programmer, len(programmer), maxProgrammerName)
	}
	return fmt.Sprintf("//%s JOB (SYS),'%s',\n//             CLASS=A,MSGCLASS=H,MSGLEVEL=(1,1),\n//             REGION=4096K", ljust(jn, 8), programmer), nil
}

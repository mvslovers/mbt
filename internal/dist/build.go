package dist

import (
	"archive/tar"
	"archive/zip"
	"compress/gzip"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"time"

	jcltpl "github.com/mvslovers/mbt/templates/jcl"

	"github.com/mvslovers/mbt/internal/tpl"
	"github.com/mvslovers/mbt/internal/version"
)

// Options for one package run.
type Options struct {
	Root, DistDir, BuildDir string
	Log                     func(string)
	// Mtime stamps the archive members; zero means the files' own times.
	Mtime time.Time
}

// Module is what the SYSMOD needs of a [[module]].
type Module struct {
	Name    string
	Aliases []string
	// System: the module goes into a system library ([module.NAME.smp],
	// mbt#380); nil for a module of the product's target.
	System *SystemModule
}

func render(name string, vars map[string]string) (string, error) {
	data, err := jcltpl.Templates.ReadFile(name)
	if err != nil {
		return "", err
	}
	return tpl.SafeSubstitute(string(data), vars), nil
}

// statsDate is the commit date, so xmit370's ISPF statistics are
// reproducible; outside a checkout the files' times are used.
func statsDate(root string) string {
	cmd := exec.Command("git", "log", "-1", "--format=%cd", "--date=format:%Y-%m-%d")
	cmd.Dir = root
	out, err := cmd.Output()
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(out))
}

// Build writes <name>-<version>-dist.zip and .tar.gz into the dist dir.
// The load XMIT must already be there (mbt package builds it first).
func Build(raw map[string]any, name, ver string, modules []Module, o Options) error {
	v, err := version.Parse(ver)
	if err != nil {
		return &Error{err.Error()}
	}
	vrm := v.VRM()
	d, err := Parse(raw, vrm)
	if err != nil || d == nil {
		return err
	}
	if len(modules) == 0 {
		return errf("[distribution] needs at least one [[module]] to ship (ship = false leaves a module out)")
	}
	for _, w := range d.Warnings {
		o.Log("WARNING: " + w)
	}
	prefix := name + "-" + ver
	allocJob, instJob, acceptJob, loadXMIT := prefix+"-alloc.jcl", prefix+"-inst.jcl", prefix+"-accept.jcl", prefix+"-load.xmit"
	out := filepath.Join(o.Root, o.DistDir)
	stage := filepath.Join(o.Root, o.BuildDir, "dist-stage")
	if err := os.MkdirAll(stage, 0o755); err != nil {
		return err
	}
	// before the XMIT is looked for: without a module for the target
	// library none is built, and "not found" would hide the real reason
	if err := checkLoadModules(d, modules); err != nil {
		return err
	}
	if _, err := os.Stat(filepath.Join(out, loadXMIT)); err != nil {
		return errf("%s not found -- the load library XMIT is built by 'mbt package' and must exist before the package is assembled", filepath.Join(o.DistDir, loadXMIT))
	}

	// ---- the shipped source libraries ----
	subst := [][2]string{{"@LINKLIB@", d.SMP.Target}, {"@VRM@", vrm}, {"@VERSION@", ver}, {"@FMID@", d.SMP.FMID}}
	for _, l := range d.Libraries {
		subst = append(subst, [2]string{"@" + d.dd(l.Target) + "@", l.Target})
	}
	sd := statsDate(o.Root)
	srcRoot := filepath.Join(stage, "src")
	files := map[string]string{d.SMP.LKLib: loadXMIT}
	for i := range d.Libraries {
		l := &d.Libraries[i]
		fname := fmt.Sprintf("%s-%s.xmit", prefix, strings.ToLower(d.dd(l.Target)))
		staged, err := stageLibrary(o.Root, l, subst, srcRoot)
		if err != nil {
			return err
		}
		args := []string{"create", "-o", filepath.Join(stage, fname), "--dsn", l.received()}
		if l.needsLatin1 {
			args = append(args, "--latin1")
		}
		if sd != "" {
			args = append(args, "--stats-date", sd)
		}
		cmd := exec.Command("xmit370", append(args, staged)...)
		cmd.Dir = o.Root
		if res, err := cmd.CombinedOutput(); err != nil {
			if _, lerr := exec.LookPath("xmit370"); lerr != nil {
				return errf("xmit370 not found on PATH. It is part of the cc370 toolchain (make -C cc370 install); the release CI already installs it.")
			}
			return errf("xmit370 failed for %s (%v):\n%s", staged, err, strings.TrimSpace(string(res)))
		}
		files[l.received()] = fname
		if l.delivers() {
			o.Log(fmt.Sprintf("Packaged %s (%s -> %s, %d %s elements via %s)", fname, l.Dir, l.Target, len(l.Elements), l.Element, l.Stage))
		} else {
			o.Log(fmt.Sprintf("Packaged %s (%s -> %s)", fname, l.Dir, l.Target))
		}
	}
	os.RemoveAll(srcRoot)
	if err := checkElementNames(d); err != nil {
		return err
	}
	assignDDs(d)
	if err := setSystems(d, o.Root, modules); err != nil {
		return err
	}
	if _, err := applyDDs(d); err != nil {
		return err
	}

	// ---- the SYSMOD and the jobs ----
	names := make([]string, 0, len(modules))
	aliases := map[string][]string{}
	for _, m := range modules {
		if m.System != nil {
			continue
		}
		names = append(names, m.Name)
		if len(m.Aliases) > 0 {
			aliases[m.Name] = m.Aliases
		}
	}
	mcs, err := AssembleMCS(d, names, name, ver, aliases)
	if err != nil {
		return err
	}
	plan := receivePlan(d, files)
	jcA, err := jobcard(jobName(name, "ALC"), upperCut(name, 12)+" ALLOC")
	if err != nil {
		return err
	}
	allocJCL, err := renderAllocJob(d, jcA, name, ver, instJob)
	if err != nil {
		return err
	}
	summary := []string{"//*   DELOLD    make the RECEIVE targets absent"}
	for _, r := range plan {
		summary = append(summary, fmt.Sprintf("//*   %s %s", ljust(r.step, 9), r.file), "//*               -> "+r.dsn)
	}
	summary = append(summary, systemSummary(d)...)
	cleanupNote := "//*   CLEANUP   scratch the staging library, now spent"
	loadsOnly := "//* SMP handles the load modules only. The sample library is a plain\n" +
		"//* PDS restored by TSO RECEIVE and is none of SMP's business: the\n" +
		"//* product owns those patterns, the site owns the copies it makes of\n" +
		"//* them. See the README for which member goes where."
	applyWhat := "copy the load modules into the target library"
	applyChkRC := "RC=0"
	if len(d.delivered()) > 0 {
		cleanupNote = "//*   CLEANUP   scratch the staging libraries, now spent"
		loadsOnly = elementNote(d)
		applyWhat = "copy load modules and elements into target libraries"
	}
	if d.hasSRC() {
		applyChkRC = "RC<=4"
	}
	loadsOnly += systemScope(d)
	// the steps before the RECV that every SMP step names (preRecvGates)
	before := preRecvGates(d, plan[len(plan)-1].step)
	gates := func(more ...string) []string { return append(append([]string{}, before...), more...) }
	// With accept_fmid the install job ends after the APPLY: ACCEPT is the
	// point without a way back, so it is a job of its own that the user
	// submits (acceptJCL), and it takes the CLEANUP with it, since SMP reads
	// the staging libraries again at the ACCEPT.
	var acceptSummary, acceptStep, cleanup, acceptJCL string
	if d.SMP.AcceptFMID {
		acceptSummary = "//*   (ACCEPT and CLEANUP are a job of their own, see the end)"
		acceptStep = renderInstallEnd(d, acceptJob)
		cleanup = "//"
		jcX, err := jobcard(jobName(name, "ACC"), upperCut(name, 12)+" ACCEPT")
		if err != nil {
			return err
		}
		acceptJCL, err = renderAcceptJob(d, jcX, name, ver, instJob)
		if err != nil {
			return err
		}
	} else {
		acceptSummary = "//*   (no ACCEPT -- this level never becomes the restore base)\n" + cleanupNote
		acceptStep = "//*"
		cleanup, err = renderCleanupStep(d, "APPLY.HMASMP", append([]string{applyCheckGate(d), recvGate}, reversed(before)...)...)
		if err != nil {
			return err
		}
	}
	jcI, err := jobcard(jobName(name, "INS"), upperCut(name, 12)+" INSTALL")
	if err != nil {
		return err
	}
	// the job twice: once without the assembler source, held to the 71
	// columns of the job's cards (readSource has held the source to 80)
	renderInst := func(src *string) (string, error) {
		return render("smpinst.jcl.tpl", map[string]string{
			"JOBCARD": jcI, "PRODUCT": name, "VERSION": ver, "FMID": d.SMP.FMID,
			"ALLOC_JOB": allocJob, "EDIT_PREFIX": xmitEditPrefix, "LKLIB": d.SMP.LKLib,
			"RECEIVE_SYSMOD":  receiveSysmod(d, mcs, plan[len(plan)-1].step, src),
			"RECEIVE_SUMMARY": strings.Join(summary, "\n"), "RECEIVE_STEPS": renderReceiveSteps(plan),
			"APPLY_DDS": renderApplyDDs(d),
			"RECV_DDS":  renderRecvDDs(d), "SMP_SCOPE": loadsOnly, "APPLY_WHAT": applyWhat,
			"APPLYCHK_EXEC":  condCard("//APPLYCHK EXEC SMPAPP,COND=", gates(recvGate)),
			"APPLY_EXEC":     condCard("//APPLY   EXEC SMPAPP,COND=", gates(recvGate, applyCheckGate(d))),
			"CHECK_RC":       applyChkRC,
			"ACCEPT_SUMMARY": acceptSummary, "ACCEPT_STEP": acceptStep,
			"CLEANUP_STEP":    cleanup,
			"NO_RESTORE_NOTE": noRestoreNote(d), "RERUN_NOTE": rerunNote(d),
		})
	}
	noSource := ""
	checkJCL, err := renderInst(&noSource)
	if err != nil {
		return err
	}
	instJCL, err := renderInst(nil)
	if err != nil {
		return err
	}
	for _, line := range ElementReport(d) {
		o.Log(line)
	}
	if err := checkCardText(allocJCL, allocJob); err != nil {
		return err
	}
	if err := checkCardText(checkJCL, instJob); err != nil {
		return err
	}
	if acceptJCL != "" {
		if err := checkCardText(acceptJCL, acceptJob); err != nil {
			return err
		}
		if err := os.WriteFile(filepath.Join(stage, acceptJob), []byte(acceptJCL), 0o644); err != nil {
			return err
		}
	}
	os.WriteFile(filepath.Join(stage, allocJob), []byte(allocJCL), 0o644)
	os.WriteFile(filepath.Join(stage, instJob), []byte(instJCL), 0o644)
	generated := allocJob + " and " + instJob
	if acceptJCL != "" {
		generated = allocJob + ", " + instJob + " and " + acceptJob
	}
	o.Log(fmt.Sprintf("Generated %s (FMID %s) in %s/", generated, d.SMP.FMID, filepath.Join(o.BuildDir, "dist-stage")))

	// ---- archive ----
	type item struct{ arc, src string }
	var payload []item
	if d.Readme != "" {
		p := filepath.Join(o.Root, d.Readme)
		if _, err := os.Stat(p); err != nil {
			return errf("[distribution] readme = '%s' does not exist", d.Readme)
		}
		payload = append(payload, item{"README.md", p})
	}
	payload = append(payload, item{loadXMIT, filepath.Join(out, loadXMIT)})
	for _, r := range plan {
		if r.dsn != d.SMP.LKLib {
			payload = append(payload, item{r.file, filepath.Join(stage, r.file)})
		}
	}
	payload = append(payload, item{allocJob, filepath.Join(stage, allocJob)}, item{instJob, filepath.Join(stage, instJob)})
	if acceptJCL != "" {
		payload = append(payload, item{acceptJob, filepath.Join(stage, acceptJob)})
	}
	for _, e := range d.Extra {
		p := filepath.Join(o.Root, e)
		if st, err := os.Stat(p); err != nil || st.IsDir() {
			return errf("[distribution] extra = '%s' does not exist", e)
		}
		payload = append(payload, item{filepath.Base(e), p})
	}
	var arcs []archiveItem
	for _, it := range payload {
		arcs = append(arcs, archiveItem{prefix + "/" + it.arc, it.src})
	}
	if err := writeZip(filepath.Join(out, prefix+"-dist.zip"), arcs, o.Mtime); err != nil {
		return err
	}
	if err := writeTarGz(filepath.Join(out, prefix+"-dist.tar.gz"), arcs, o.Mtime); err != nil {
		return err
	}
	o.Log(fmt.Sprintf("Packaged %s-dist.zip and %s-dist.tar.gz (%d files)", prefix, prefix, len(payload)))
	return nil
}

// stageLibrary copies a library directory with placeholders substituted;
// subdirectories and dot-files are skipped, as xmit370 does.  Text is read
// with universal newlines, as v2 read it.
//
// A library delivered as SMP elements is not substituted into -- its
// columns reach the card images unchanged -- but checked: every member must
// survive the conversion to 80-column EBCDIC records, and the members become
// the library's elements.
func stageLibrary(root string, l *Library, subst [][2]string, stageRoot string) (string, error) {
	src := filepath.Join(root, l.Dir)
	if st, err := os.Stat(src); err != nil || !st.IsDir() {
		return "", errf("[[distribution.library]] dir = '%s' is not a directory", l.Dir)
	}
	dest := filepath.Join(stageRoot, strings.ToLower(ddnameOf(l.Target)))
	os.RemoveAll(dest)
	if err := os.MkdirAll(dest, 0o755); err != nil {
		return "", err
	}
	entries, _ := os.ReadDir(src)
	sort.Slice(entries, func(i, j int) bool { return entries[i].Name() < entries[j].Name() })
	count := 0
	var names, problems []string
	owner := map[string]string{}
	l.records, l.needsLatin1 = 0, false
	for _, e := range entries {
		if !e.Type().IsRegular() || strings.HasPrefix(e.Name(), ".") {
			continue
		}
		member, err := memberName(filepath.Join(l.Dir, e.Name()))
		if err != nil {
			return "", err
		}
		data, err := os.ReadFile(filepath.Join(src, e.Name()))
		if err != nil {
			return "", err
		}
		text := strings.ReplaceAll(strings.ReplaceAll(string(data), "\r\n", "\n"), "\r", "\n")
		if l.delivers() {
			file := filepath.Join(l.Dir, e.Name())
			if prev, dup := owner[member]; dup {
				return "", errf("%s and %s are both member %s of %s. Rename one of them.", prev, file, member, l.Dir)
			}
			owner[member] = file
			converted, latin1, probs := checkMember(file, text)
			if len(probs) == 0 && strings.TrimSpace(converted) == "" {
				probs = []string{file + ": the member is empty"}
			}
			problems = append(problems, probs...)
			text = converted
			l.needsLatin1 = l.needsLatin1 || latin1
			l.records += strings.Count(text, "\n")
			names = append(names, member)
		} else {
			for _, s := range subst {
				text = strings.ReplaceAll(text, s[0], s[1])
			}
		}
		if err := os.WriteFile(filepath.Join(dest, e.Name()), []byte(text), 0o644); err != nil {
			return "", err
		}
		count++
	}
	if count == 0 {
		return "", errf("[[distribution.library]] dir = '%s' contains no members", l.Dir)
	}
	if len(problems) > 0 {
		return "", errf("[[distribution.library]] dir = '%s' (%s elements) cannot be delivered as 80-column records:\n    %s", l.Dir, l.Element, capProblems(problems, 20))
	}
	l.Elements = sortedElements(names)
	return dest, nil
}

type archiveItem struct{ name, src string }

func mtimeOf(src string, fixed time.Time) time.Time {
	if !fixed.IsZero() {
		return fixed
	}
	if st, err := os.Stat(src); err == nil {
		return st.ModTime()
	}
	return time.Now()
}

func writeZip(path string, items []archiveItem, mtime time.Time) error {
	f, err := os.Create(path)
	if err != nil {
		return err
	}
	defer f.Close()
	z := zip.NewWriter(f)
	for _, it := range items {
		data, err := os.ReadFile(it.src)
		if err != nil {
			return err
		}
		w, err := z.CreateHeader(&zip.FileHeader{Name: it.name, Method: zip.Deflate, Modified: mtimeOf(it.src, mtime)})
		if err != nil {
			return err
		}
		if _, err := w.Write(data); err != nil {
			return err
		}
	}
	if err := z.Close(); err != nil {
		return err
	}
	return f.Close()
}

func writeTarGz(path string, items []archiveItem, mtime time.Time) error {
	f, err := os.Create(path)
	if err != nil {
		return err
	}
	defer f.Close()
	gz := gzip.NewWriter(f)
	tw := tar.NewWriter(gz)
	for _, it := range items {
		data, err := os.ReadFile(it.src)
		if err != nil {
			return err
		}
		h := &tar.Header{Name: it.name, Mode: 0o644, Size: int64(len(data)), Typeflag: tar.TypeReg, ModTime: mtimeOf(it.src, mtime), Format: tar.FormatPAX}
		if err := tw.WriteHeader(h); err != nil {
			return err
		}
		if _, err := tw.Write(data); err != nil {
			return err
		}
	}
	if err := tw.Close(); err != nil {
		return err
	}
	if err := gz.Close(); err != nil {
		return err
	}
	return f.Close()
}

package dist

import (
	"strings"
	"testing"
)

// header: the comment cards of a job up to the given step, joined to one line
// of single blanks, so that a sentence reads the same however it wraps.
func header(t *testing.T, jcl, step string) string {
	t.Helper()
	head, _, found := strings.Cut(jcl, "\n"+step+" ")
	if !found {
		t.Fatalf("no step %s:\n%s", step, jcl)
	}
	return prose(head)
}

func prose(jcl string) string {
	var words []string
	for _, l := range strings.Split(jcl, "\n") {
		if c, ok := strings.CutPrefix(l, "//*"); ok {
			words = append(words, strings.Fields(c)...)
		}
	}
	return strings.Join(words, " ")
}

// With a delete list the APPLY may delete an earlier level, and SMP then
// refuses the RESTORE of this one (mbt#397). The install job says so before
// the APPLY, and no text promises a RESTORE without that limit.
func TestRestoreTextWithDelete(t *testing.T) {
	inst, acc := buildJobs(t, map[string]any{"delete": []any{"TABC090"}})
	for _, want := range []string{
		"NO RESTORE AFTER AN UPGRADE -- READ BEFORE YOU SUBMIT",
		"If this install replaces an earlier release, SMP refuses a RESTORE of this one: RC 12 with HMA2452, even before the ACCEPT.",
		"take a copy of the libraries of the product and of the SMP data sets, together.",
		"After a first install a RESTORE works until the ACCEPT.",
		"SMP refuses that RESTORE (RC 12, HMA2452) if this install replaced an earlier release.",
	} {
		if !strings.Contains(header(t, inst, "//APPLY  "), want) {
			t.Errorf("install job lacks before the APPLY: %q", want)
		}
	}
	for _, want := range []string{
		"After a first install a RESTORE can still take it out again. If this install replaced an earlier release, SMP refuses the RESTORE: RC 12 with HMA2452.",
		"If you RESTORE it (a first install only), or never ACCEPT it,",
	} {
		if !strings.Contains(prose(inst), want) {
			t.Errorf("install job lacks %q", want)
		}
	}
	want := "After a first install a RESTORE can still take the function out again until the ACCEPT. If this install replaced an earlier release, SMP refuses that RESTORE with RC 12 and HMA2452, even before the ACCEPT."
	if !strings.Contains(prose(acc), want) {
		t.Errorf("accept job lacks %q:\n%s", want, acc)
	}
	for _, not := range []string{"not accepted: a RESTORE can still take it", "Until the ACCEPT a RESTORE", "without a way back"} {
		if strings.Contains(prose(inst)+" "+prose(acc), not) {
			t.Errorf("unlimited promise left: %q", not)
		}
	}
}

// Without a delete list nothing is deleted and the texts stay as they were.
func TestRestoreTextWithoutDelete(t *testing.T) {
	inst, acc := buildJobs(t, nil)
	for _, want := range []string{
		"(REJECT if it is only received, RESTORE if it is applied), then submit the job again. The SYSMOD travels",
		"The function is APPLIED, not accepted: a RESTORE can still take it out again.",
		"ACCEPT is the point without a way back, so the decision is yours.",
		"If you RESTORE it, or never ACCEPT it, scratch the staging",
	} {
		// the card of a single "*" between two paragraphs is not prose
		if !strings.Contains(strings.ReplaceAll(prose(inst), " * ", " "), want) {
			t.Errorf("install job lacks %q", want)
		}
	}
	want := "Until the ACCEPT a RESTORE can still take the function out again. ACCEPT is the point without a way back,"
	if !strings.Contains(prose(acc), want) {
		t.Errorf("accept job lacks %q:\n%s", want, acc)
	}
	if strings.Contains(inst+acc, "HMA2452") {
		t.Error("a package without delete warns about HMA2452")
	}
}

// accept_fmid = false: the same warning, with no ACCEPT to speak of.
func TestRestoreTextWithDeleteWithoutAccept(t *testing.T) {
	inst, _ := buildJobs(t, map[string]any{"delete": []any{"TABC090"}, "accept_fmid": false})
	head := header(t, inst, "//APPLY  ")
	_, note, found := strings.Cut(head, "READ BEFORE YOU SUBMIT")
	if !found {
		t.Fatalf("no warning before the APPLY:\n%s", inst)
	}
	note, _, _ = strings.Cut(note, "WHAT THIS JOB DOES")
	for _, want := range []string{"RC 12 with HMA2452.", "After a first install a RESTORE works."} {
		if !strings.Contains(note, want) {
			t.Errorf("warning lacks %q: %s", want, note)
		}
	}
	if strings.Contains(note, "ACCEPT") {
		t.Errorf("warning names an ACCEPT there is none of: %s", note)
	}
}

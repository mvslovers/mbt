package dist

import (
	"fmt"
	"os/exec"
	"strings"
	"testing"
)

func verIDs(prefix string, n int) []string {
	var ids []string
	for i := 1; i <= n; i++ {
		ids = append(ids, fmt.Sprintf("%s%03d", prefix, i))
	}
	return ids
}

func anyIDs(ids []string) []any {
	out := make([]any, len(ids))
	for i, s := range ids {
		out[i] = s
	}
	return out
}

// The ++VER stays one card as long as it fits, and continues below column 71
// when it does not (mbt#403).
func TestVerStatement(t *testing.T) {
	pad := strings.Repeat(" ", len("++VER(Z038) DELETE("))
	for name, tc := range map[string]struct {
		req, del []string
		want     string
	}{
		"neither": {nil, nil, "++VER(Z038)"},
		"six fit": {nil, verIDs("TABC", 6),
			"++VER(Z038) DELETE(TABC001,TABC002,TABC003,TABC004,TABC005,TABC006)"},
		"seven do not": {nil, verIDs("TABC", 7),
			"++VER(Z038) DELETE(TABC001,TABC002,TABC003,TABC004,TABC005,TABC006,\n" + pad + "TABC007)"},
		"three cards": {nil, verIDs("TABC", 13),
			"++VER(Z038) DELETE(TABC001,TABC002,TABC003,TABC004,TABC005,TABC006,\n" +
				pad + "TABC007,TABC008,TABC009,TABC010,TABC011,TABC012,\n" + pad + "TABC013)"},
		"both on one card": {verIDs("TXYZ", 1), verIDs("TABC", 4),
			"++VER(Z038) REQ(TXYZ001) DELETE(TABC001,TABC002,TABC003,TABC004)"},
		"DELETE does not fit behind REQ": {verIDs("TXYZ", 1), verIDs("TABC", 5),
			"++VER(Z038) REQ(TXYZ001)\n      DELETE(TABC001,TABC002,TABC003,TABC004,TABC005)"},
		"both wrap": {verIDs("TXYZ", 8), verIDs("TABC", 8),
			"++VER(Z038) REQ(TXYZ001,TXYZ002,TXYZ003,TXYZ004,TXYZ005,TXYZ006,\n" +
				"                TXYZ007,TXYZ008)\n" +
				"      DELETE(TABC001,TABC002,TABC003,TABC004,TABC005,TABC006,TABC007,\n" +
				"             TABC008)"},
	} {
		got := strings.Join(verStatement(SMP{System: "Z038", Prereq: tc.req, Delete: tc.del}), "\n")
		if got != tc.want {
			t.Errorf("%s:\n--- got\n%s\n--- want\n%s", name, got, tc.want)
		}
	}
}

// Every length of both lists: no card past column 71 and no id lost, added or
// moved. AssembleMCS runs its own card check on the whole SYSMOD.
func TestVerStatementEveryLength(t *testing.T) {
	for r := 0; r <= 20; r++ {
		for n := 0; n <= 40; n++ {
			req, del := verIDs("TXYZ", r), verIDs("TABC", n)
			cfg := elemCfg()
			smp := cfg["distribution"].(map[string]any)["smp"].(map[string]any)
			smp["prereq"], smp["delete"] = anyIDs(req), anyIDs(del)
			d, err := Parse(cfg, "V1R0M0")
			if err != nil {
				t.Fatal(err)
			}
			if _, err := AssembleMCS(d, []string{"ABCMOD"}, "abc", "1.0.0", nil); err != nil {
				t.Fatalf("REQ %d, DELETE %d: %v", r, n, err)
			}
			want := "++VER(Z038)"
			if r > 0 {
				want += "REQ(" + strings.Join(req, ",") + ")"
			}
			if n > 0 {
				want += "DELETE(" + strings.Join(del, ",") + ")"
			}
			got := strings.Join(verStatement(d.SMP), "")
			if strings.ReplaceAll(got, " ", "") != want {
				t.Fatalf("REQ %d, DELETE %d: %s", r, n, got)
			}
		}
	}
}

// A whole package with a long list: Build holds every generated job to column
// 71, and the install job carries the wrapped statement.
func TestPackageWithLongDelete(t *testing.T) {
	if _, err := exec.LookPath("xmit370"); err != nil {
		t.Skip("xmit370 not on PATH")
	}
	inst, acc := buildJobs(t, map[string]any{"delete": anyIDs(verIDs("TOLD", 12))})
	want := "\n++VER(Z038) DELETE(TOLD001,TOLD002,TOLD003,TOLD004,TOLD005,TOLD006,\n" +
		"                   TOLD007,TOLD008,TOLD009,TOLD010,TOLD011,TOLD012)\n   /* "
	if !strings.Contains(inst, want) {
		t.Errorf("install job lacks %q", want)
	}
	for _, l := range strings.Split(inst+acc, "\n") {
		if len(l) > maxCardCol {
			t.Errorf("card past column %d: %s", maxCardCol, l)
		}
	}
}

#import "../bookmaster/bookmaster.typ": *

= Testing <ug-test>

#idx("test")
MBT runs a project's tests in three places: on the workstation, which takes
seconds and needs no MVS\; on MVS, in batch and under TSO, as load modules\;
and in a TSO session at a 3270 terminal, for what only an interactive user
sees. This chapter describes how tests are written and found, and how each
of the three runs works.

== What a Test Is <ug-test-what>

#idx("test", "return code")
A test is a program. It returns 0 when everything it checked was right, and
anything else when something was not. *That return code is all MBT relies
on:* on the workstation it is the exit code, on MVS the condition code of
the job step. A test may print what it likes.

#idx("mbtcheck.h")
The header #cmd("<mbtcheck.h>"), which comes with MBT, makes such a program
short and its output uniform (@ug-first-tstadd):

#deflist(width: 2.1in,
  [#cmd("CHECK(")#var("cond")#cmd(", ")#var("msg")#cmd(")")], [records
    one check and prints #cmd("PASS:") or #cmd("FAIL:") with #var("msg").],
  [#cmd("CHECK_EQ(")#var("got")#cmd(", ")#var("want")#cmd(", ")#var("msg")#cmd(")")],
    [the same for two numbers, printing both when they differ.],
  [#cmd("mbt_test_summary(")#var("name")#cmd(")")], [prints the summary
    and returns 0 when every check passed, else 1.],
)

MBT counts the #cmd("PASS:") and #cmd("FAIL:") lines for its report, but
decides by the return code alone. One test is one source with one
#cmd("main"), because the counters of #cmd("<mbtcheck.h>") belong to the
source that includes it.

#idx("test", "no assertions")
A test that returns 0 without printing a single #cmd("PASS:") or
#cmd("FAIL:") line has passed, but nothing in its output says what it
checked. MBT shows it as passed _with no assertions_: #cmd("no assertions")
in its row on the workstation, #cmd("(none)") beside the condition code on
MVS, and a warning at the end that names each such test. The last line then
reads #cmd("all host tests passed, ")#var("n")#cmd(" without assertions")
or #cmd("all test steps passed, ")#var("n")#cmd(" without assertions"). The
return code of #cmd("mbt test") stays 0: a test that relies on its return
code alone is legitimate. When the mark is a surprise, the test most likely
skipped its work, as one does that runs only when given an argument it did
not get (@ug-test-mvs).

== Finding the Tests <ug-test-find>

#idx("test", "discovery")
Every #cmd(".c") and #cmd(".asm") file under #cmd("test/"), in any
subdirectory, is a test, named after its file in upper case:
#cmd("test/mvs/tstgctx.c") is #cmd("TSTGCTX"). The name becomes a member
name and the #cmd("PGM=") of a job step, so it must be a valid member
name: at most eight characters, letters, digits, #cmd("@"), #cmd("#") and
#cmd("$"), not starting with a digit. A file whose name is not, and two
files that would give the same test name, are errors that name the files.
Exclude such a file, or give it a #cmd("[test.")#var("NAME")#cmd("]").

A test links its own source, the private archive of #cmd("[internal]")
(@ug-build-internal), the dependencies and the C library. #cmd("[tests]")
gives what all tests share:

```
[tests]
rent    = false
reus    = false
exclude = ["test/helpers/fixture.c"]    # under test/, but not a test
```

Every test needs #cmd("rent") and #cmd("reus"), from #cmd("[tests]") or
from its own table, as a load module does. #cmd("exclude") names files under #cmd("test/") that are
not tests, such as helpers.

=== A Test That Differs <ug-test-entry>

#idx("[test.NAME]")
A table #cmd("[test.")#var("NAME")#cmd("]") is needed only where a test
differs from the rule:

```
[test.TSTSHA]
sources = ["test/mvs/tstsha.c", "src/sha256i.c", "src/sha256u.c"]

[test.TREXXVL]
host = false                         # MVS only

[test.TISTSO]
parm = { batch = "0", tso = "1" }    # a different argument per run

[test.TSTLOAD]
fixtures = { SYSEXEC = ["test/fixtures/HELLO", "test/fixtures/EMPTY"] }
```

#deflist(width: 1.1in,
  [#cmd("sources")], [the test's sources, when it needs more than its own
    file. A source named here by another test is not a test of its own.],
  [#cmd("host")], [#cmd("false"): do not run it on the workstation, for a
    test that uses services only MVS has.],
  [#cmd("mvs")], [#cmd("false"): do not build or run it for MVS, for a test
    that needs files only the workstation has.],
  [#cmd("parm")], [the argument of the test program, the same in both MVS
    runs, or #cmd("{ batch = ..., tso = ... }") for one each
    (@ug-test-mvs).],
  [#cmd("fixtures")], [data sets the test reads on MVS
    (@ug-test-fixtures).],
)

A test table also takes the keys of a load module, such as #cmd("entry"),
#cmd("startup") and #cmd("ac") (@ug-build-module-keys).

== On the Workstation: mbt test <ug-test-host>

#idx("mbt test")#idx("host test")
#cmd("mbt test") compiles every test with the C compiler of the workstation
and runs it there: with C99 and MBT's warning options, then
#cmd("[build] cflags"), then #cmd("[build.host] cflags"). A test written in
portable C, as the ones above, runs on the workstation and on MVS from the
same source. A test with a source that is not C, such as an assembler
routine, runs on MVS only, unless #cmd("[build.host] replace") puts a C
source in its place for the workstation.

```
mbt test                       # every test
mbt test --only TSTSHA         # one; repeat --only for more
mbt test -v                    # the commands and every line of output
```

When a test needs something on the workstation that MVS provides
otherwise, #cmd("[build.host]") supplies it for the workstation build
alone:

```
[build.host]
cflags  = ["-Wno-unused-parameter"]
sources = ["../lstring370/src/lstr#*.c"]           # extra sources
replace = { "asm/istso.asm" = "src/irx#env.c" }    # this one instead of that one
```

This is the fastest check there is: run it after every change.

== On MVS: mbt test --mvs <ug-test-mvs>

#idx("mbt test", "--mvs")#idx("TESTLIB")
#cmd("mbt test --mvs") builds the tests as load modules, sends them to the
target (@ug-targets) and runs them there:

+ The test modules go into a library of their own,
  #var("hlq")#cmd(".")#var("PROJECT")#cmd(".")#var("VvRrMm")#cmd(".TESTLIB"),
  such as #cmd("IBMUSER.SUMS.V1R0M0D.TESTLIB") for version 1.0.0-dev. Tests
  never go into the library the project deploys to.
  #cmd("[deploy] test_target") names another one.
+ MBT writes a job with two steps for each test: one runs the program in
  batch (#cmd("EXEC PGM=")), the other under TSO (#cmd("IKJEFT01") with
  #cmd("CALL")). The development library of the project
  (#cmd("[deploy] target"), @ug-deploy), or the library #cmd("--linklib")
  names, follows the test library in the #cmd("STEPLIB"), so a test can
  load the project's modules. When that library does not exist yet, the
  tests run from the test library alone, and MBT says so.
+ It submits the job, reads its output and prints a table: one row per
  test, one column for the batch run and one for the TSO run, each with
  its condition code.

Both runs exist because a program can behave differently under TSO. A test
passes only when both end with 0. #cmd("--only") #var("NAME") runs a subset,
#cmd("--no-deploy") reuses the test library already on MVS, and
#cmd("--target") names the system.

#idx("parm")
*Arguments.* #cmd("parm") becomes the #cmd("PARM=") of the batch step and
the argument of the #cmd("CALL") under TSO, and reaches
#cmd("main(argc, argv)") in both. A test whose right answer depends on where
it runs gets the expected answer this way: #cmd("{ batch = \"0\", tso =
\"1\" }") tells it whether to expect TSO. MBT passes no argument of its own,
so a test that does its work only when given one, such as
#cmd("PARM='RUN'"), needs #cmd("parm = \"RUN\"") in its
#cmd("[test.")#var("NAME")#cmd("]"). Without it the test skips itself, ends
with 0, and is shown as passed with no assertions (@ug-test-what).
An argument that does not fit on the step's card is continued on the next
one; the longest is 49 characters for the batch step and 69 for the TSO
step, enough for a data set name. #cmd("mbt test --mvs") refuses a longer
one before it uploads anything, and names the test.

#idx("APF")#idx("ac")
*Authorized tests.* A test that must run APF-authorized needs
#cmd("ac = 1") in its #cmd("[test.")#var("NAME")#cmd("]") as well as
libraries that are APF-authorized. A library on the APF list is not enough
by itself: a module without #cmd("ac = 1") runs unauthorized from it,
#cmd("__isauth()") returns 0, and the test fails in a way that looks like a
wrong answer, not like a wrong attribute.

=== Fixtures <ug-test-fixtures>

#idx("fixture")
A test that reads members of a partitioned data set on MVS declares them as
fixtures: for each DD name, the files that become its members.

```
fixtures = { SYSEXEC = ["test/fixtures/HELLO"], SYSPROC = ["test/fixtures/OLD"] }
```

Before each run, MBT allocates one partitioned data set per test and DD name,
#var("hlq")#cmd(".")#var("PROJECT")#cmd(".FIX.")#var("TEST")#cmd(".")#var("DD"),
sized to what it will hold, loads each file as a member named after the
file in upper case, and adds the DD statement to both steps of the test. A
member is visible only under the DD that declares it, so a test of a search
order can give one DD a member the other lacks.

An empty line of a file is loaded as a line of blanks, the same record in an
80-byte member; the load would otherwise drop it without a word.

=== When the Run Itself Fails <ug-test-fail>

#idx("mbt test", "return codes")
A test that fails and a run that could not test anything are different
things, and the return code of #cmd("mbt test --mvs") tells them apart:

#tab(caption: [Return codes of mbt test --mvs])[
  #table(columns: (0.6in, 1fr),
    [Code], [Meaning],
    [0], [every test passed in both runs.],
    [1], [at least one test failed.],
    [2], [the configuration is wrong: no test modules built, a fixture
      that is wrong or whose file cannot be read.],
    [4], [the job could not run or its output could not be read: the
      submit failed, JES rejected it, the wait for it ran out, or mvsMF
      could not return its output. MBT shows the reason, and the generated job is in
      #cmd("build/test-runner.jcl").],
    [5], [a fixture could not be loaded, for example because its data set
      ran out of space. The table is shown, but those tests did not run
      against what they declared. 5 is reported before 1.],
  )
] <ug-test-rc>

When only part of the output could be read, the steps whose result is
missing show #cmd("??") and count neither as passed nor as failed.

== Everything: mbt check <ug-test-check>

#idx("mbt check")
#cmd("mbt check") runs the tests on the workstation and then on MVS. When
the first run fails, the second does not start.

== Interactive Tests: mbt test --tso <ug-test-tso>

#idx("mbt test", "--tso")#idx("TN3270")
Some things can only be tested the way a user meets them: a full-screen
dialog, a TSO command's prompts, the messages at the terminal. For these,
MBT runs a TSO session of its own over TN3270, as the user of the target's
#cmd("[tn3270]") (@ug-targets), and drives it from Lua.

Each file #cmd("test/tso/*.lua") is one such test. It returns a function
that receives the session:

```
-- test/tso/time.lua
return function(t)
  t:logon()
  t:type("TIME"):enter()
  t:expect("TIME-")
  t:logoff()
end
```

#deflist(width: 1.9in,
  [#cmd("t:logon()"), #cmd("t:logoff()")], [log on as the target's user, and
    off.],
  [#cmd("t:type(")#var("s")#cmd(")")], [type #var("s") at the cursor\; it
    returns the session, so #cmd(":enter()") can follow.],
  [#cmd("t:enter()"), #cmd("t:pf(")#var("n")#cmd(")"), #cmd("t:pa(")#var("n")#cmd(")"),
    #cmd("t:clear()"), #cmd("t:tab()")], [the keys. Each waits for the
    keyboard\; #cmd("t:enter{ wait = false }") sends and returns at once,
    for a program that keeps the keyboard locked while it runs.],
  [#cmd("t:expect(")#var("text")#cmd(", { timeout = ")#var("s")#cmd(" })")],
    [wait until #var("text") is on the screen\; if it does not come, the
    test fails and shows the screen it saw.],
  [#cmd("t:screen()"), #cmd("t:text()"), #cmd("t:cursor()")], [read the
    screen and the cursor position.],
  [#cmd("t:color(")#var("row")#cmd(", ")#var("col")#cmd(")")], [the colour
    at a position, counted from 1: a name such as #cmd("\"red\"") or
    #cmd("\"green\"").],
  [#cmd("t:badattrs()")], [the attribute pairs in the data stream that the
    3270 does not define, since the last call. An emulator such as IBM
    Personal Communications refuses a screen with one of them, x3270
    does not\; a test that calls #cmd("t:badattrs()") after each screen
    finds it. Empty when all are valid.],
  [#cmd("t.testlib")], [the name of the test library #cmd("mbt test
    --mvs") uses, for a session that calls one of the tests.],
)

#idx("t:color")
A program can mark what it shows with colour: an error in red, an answer
in green. #cmd("t:color") reads the colour of a position, so that a test
can check it. The row and the column are the ones of #cmd("t:cursor()"). On
MVS/CE, the lines TSO writes are red and the command a user types is
green:

#fig(caption: [A test that checks colours])[
  #code(read("../ex/ug-test/colour.lua"), numbers: true)
] <ug-test-tso-color>

#fig(caption: [Running it])[
  #screen(raw(read("../ex/ug-test/colour.txt")))
] <ug-test-tso-color-run>

The test finds the row of the answer to #cmd("TIME") on the screen, and
asks for the colour of its first character and of the command above it. A
failed #cmd("assert") fails the test with the message and the line. The
names, and how MBT arrives at the colour of a position, are in _MBT
Reference_, "The TSO Test API".

Each file gets its own logon, and the session is logged off whatever
happens. #cmd("mbt test --tso") does not deploy the test modules itself:
run #cmd("mbt test --mvs") first when a session needs them. Data sets a
session works on -- an exec, a CLIST, input -- come from the repository:
#cmd("[tso.")#var("NAME")#cmd("] fixtures") in #cmd("mbt.toml") names them
by key, MBT loads them before the session, and the test finds their names in
#cmd("t.fixtures") (_MBT Reference_, "The TSO Test API").

#idx("mbt target", "ping --tso")
Right after a system starts, mvsMF can answer before TSO takes logons:
HTTPD starts before VTAM and TCAS are done, and on MVS/CE the logon works
a second or two later. So #cmd("mbt target ping --wait") is no proof that
#cmd("mbt test --tso") can start. #cmd("mbt target ping --tso --wait")
#var("seconds") waits for both under one deadline: it logs on as the
target's #cmd("[tn3270]") user up to #cmd("READY") and off again, with the
same TN3270 client the tests use.

The terminal is a 24x80 model 2 unless the target's #cmd("[tn3270]") or
the test's #cmd("[tso.")#var("NAME")#cmd("]") gives a #cmd("size"),
columns first as x3270 writes it: #cmd("\"80x43\"") for a model 4,
#cmd("\"160x62\"") for an oversize screen. The logon and TSO line mode stay
on 24x80\; a full-screen dialog that switches to the larger screen shows all
its rows in #cmd("t:screen()").

```
[tso.ISPFMENU]
size = "160x62"
```

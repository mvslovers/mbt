#import "../bookmaster/bookmaster.typ": *

= Packaging and SMP Installation <ug-package>

#idx("mbt package")#idx("SMP")
A release of a project is a set of files: the load modules for MVS, the
library for other projects, and, for a product that is installed on MVS,
an installation package for SMP, the System Modification Program of MVS
3.8j. #cmd("mbt package") writes all of them into #cmd("dist/"). This
chapter describes those files, how a project describes its SMP package, how
its function identifier is chosen, and what an operator should check after
an installation.

== What mbt package Writes <ug-package-files>

#idx("dist directory")
#cmd("mbt package") builds the project, load modules and library both, and
then writes the release files. @ug-package-run shows it for the project
#cmd("sums") of @ug-build, with the SMP package described below.

#fig(caption: [Packaging a release])[
  #screen(raw(read("../ex/ug-package/package.txt")))
] <ug-package-run>

#deflist(width: 2.5in,
  [#var("name")#cmd("-")#var("version")#cmd("-load.xmit")], [the load
    modules, as a TSO TRANSMIT file of a load library.],
  [#var("name")#cmd("-")#var("version")#cmd("-lib.tar.gz")], [the library
    and its headers, in #cmd("lib/") and #cmd("include/"): what
    #cmd("mbt deps") of another project fetches (@ug-deps).],
  [#var("name")#cmd("-")#var("version")#cmd("-dist.zip"), #cmd(".tar.gz")],
    [the installation package for an operator to unpack: the load modules,
    one TRANSMIT file per text library
    (#var("name")#cmd("-")#var("version")#cmd("-")#var("qualifier")#cmd(".xmit")),
    the jobs that install them, the README, and the #cmd("extra") files
    under their own names.],
)

The library archive is written only for a project with #cmd("[lib]"), the
installation package only for one with #cmd("[distribution]"). A project
with #cmd("[distribution]") but no load module to ship is an error: there
is nothing to install (@ug-package-noship).

== Describing the Package <ug-package-describe>

#idx("[distribution]")#idx("[smp]")
Two tables turn #cmd("mbt package") into a product installation:

#fig(caption: [The installation package of sums])[
  #code(read("../ex/ug-package/dist.toml"))
] <ug-package-toml>

#cmd("[distribution]") says what goes into the package besides the load
modules:

#deflist(width: 2.4in,
  [#cmd("readme")], [the file the operator reads first. It is shipped as
    #cmd("README.md").],
  [#cmd("extra")], [further files to ship as they are, such as a disk
    image the project builds.],
  [#cmd("[distribution.library.")#var("dir")#cmd("]")], [a library of
    text members made from the directory #var("dir") of the project, such
    as sample JCL and procedures. It travels as a TRANSMIT file of its own
    and is received with TSO #cmd("RECEIVE"), outside SMP, into
    #cmd("target"), by default #var("NAME")#cmd(".")#var("DIR"). With
    #cmd("element = \"MAC\"") or #cmd("\"SRC\"") SMP installs it
    instead, one element per member (@ug-package-elements).],
)

#cmd("[smp]") describes the SMP side: above all the function identifier,
and the data sets the modules pass through. The #cmd("fmid") of
@ug-package-toml is set by hand because #cmd("sums") is at
#cmd("1.0.0-dev"), a prerelease: MBT gives a prerelease no identifier of
its own (@ug-package-prerelease).

#idx("DD name")
*DD names.* The line #cmd("WARNING") in @ug-package-run is about the DD name
of the target library. SMP addresses each library by a DD name and stores it
with every element it installs, and MBT uses the last qualifier of the data
set name. The default target #var("NAME")#cmd(".LINKLIB") is therefore known
as #cmd("LINKLIB"), the name of #cmd("SYS1.LINKLIB") in the SMP procedures.
The installation works, but a later run of the standard procedures resolves
that name to the system library. Give each library a DD name of its own with
#cmd("target_dd"), #cmd("distlib_dd") and #cmd("lklib_dd") in #cmd("[smp]"),
and with #cmd("target_dd") and #cmd("distlib_dd") in a library with
#cmd("element"). Set them before the first installation: the elements SMP has
already recorded stay under the old name (_MBT Reference_, "DD Names").

== Modules That Stay Out of the Package <ug-package-noship>

#idx("ship")#idx("test tool")
Every #cmd("[module.")#var("NAME")#cmd("]") goes into the package. Some
modules should not: a test tool that a TSO test (@ug-test-tso) calls, for
instance, which belongs in the development library next to the product's
own modules but must not reach the library SMP owns. Write
#cmd("ship = false") in its table:

```
[module.TESTTOOL]
sources = ["test/tool/*.c"]
rent    = false
reus    = false
ship    = false
```

MBT builds the module and #cmd("mbt deploy") puts it into the development
library, as for any other module\; #cmd("mbt package") and #cmd("mbt dist")
leave it out of the load TRANSMIT file and out of the SYSMOD. The default is
#cmd("true"). A value that is not #cmd("true") or #cmd("false") stops MBT with
a configuration error.

A module with #cmd("ship = false") does not count as a module to ship. A
project whose #cmd("[distribution]") has none left is refused: #cmd("mbt
package") stops with return code 2 and says that the table needs at least one
module to ship. A project without #cmd("[distribution]") and with no module to
ship gets no load TRANSMIT file.

== A Module for a System Library <ug-package-system>

#idx("system library")
#idx("LPALIB")
Some modules do not belong in the product's library at all: an SVC routine
is loaded from #cmd("SYS1.LPALIB") at the IPL. Give such a module a table
#cmd("smp") (_MBT Reference_, "[module.NAME.smp]"):

```
[module.IGX00011]
entry   = "IGX00011"
startup = false
sources = ["asm/igx00011.asm"]
rent    = true
reus    = true
refr    = true

[module.IGX00011.smp]
syslib  = "LPALIB"
distlib = "AOST4"
source  = true
```

SMP then owns the module where it runs: the SYSMOD's JCLIN link-edits it into
#cmd("SYS1.LPALIB"), and the #cmd("ACCEPT") keeps it in #cmd("SYS1.AOST4"),
as IBM's own modules are kept. A copy job after every installation is no
longer needed, and an upgrade replaces the module there (a #cmd("RESTORE")
of such a module has not been measured).

The module travels as its source, not as a load module. The installation job
assembles it with the target system's own IFOX00 and macros, so the user gets
the source of the code that runs in supervisor state, and the system's own
mappings of its control blocks go into it. It must therefore be a single
#cmd(".asm") file that IFOX00 assembles with return code 0. #cmd("mbt
build") and #cmd("mbt deploy") build it as before, for testing.

Two return codes change: the #cmd("APPLY") and the #cmd("ACCEPT") end with 4,
because the module is not yet in the library SMP links it into
(_MBT Reference_, "A Module in a System Library"). The module takes effect at the next IPL with
#cmd("CLPA"), which the operator does\; say so in the product's installation
guide.

#idx("REFR")
#note[*A copy of the module already in the library.* Take it out before the
first #cmd("APPLY") (not measured as a sequence\; derived from the first
installation, where nothing is there to include). If #cmd("SYS1.LPALIB")
holds a copy of the module that SMP did not put there (one copied by hand for an earlier release, say), the
#cmd("APPLY") links that copy into the new module. Measured on TK5 with a
copy that was not refreshable: the module in the library is reentrant and
reusable but *not* refreshable, although the #cmd("PARM") says #cmd("REFR").
SMP does not report it, and the #cmd("ACDS") still records #cmd("REFR"). Check
the attributes of the module in the library itself, with #cmd("IEHLIST"), or
in the listing of the link edit (_MBT Reference_, "A Module in a System
Library").]

== The Installation Jobs <ug-package-jobs>

#idx("installation job")
The package holds three jobs, or two with #cmd("[smp] accept_fmid = false").
The operator uploads the TRANSMIT files to MVS
in binary, as files of 80-byte records, runs the allocation job once (a
second run ends with an error, @ug-package-again), puts the names of the uploaded files into the installation job, and submits it.
The installation job ends after the #cmd("APPLY"). The operator tries the
product, and submits the accept job when it is to stay.

*The allocation job*, #var("name")#cmd("-")#var("version")#cmd("-alloc.jcl"),
allocates the target library and the distribution library, by default
#var("NAME")#cmd(".LINKLIB") and #var("NAME")#cmd(".A")#var("xxxx")#cmd("LOD").
It has no step that deletes them, on purpose: after an installation the
distribution library holds what SMP accepted, and scratching it would leave
SMP reporting a level that is no longer there.

The job puts every library on a volume you name. Its two symbolic parameters,
#cmd("TGTVOL") for the target libraries and #cmd("DLBVOL") for the
distribution libraries, are set on the #cmd("PROC") statement at the top of
the job, and default to the volumes of an MVS/CE system, #cmd("MVSRES") and
#cmd("SMP000"). *On TK5, set #cmd("TGTVOL=TK5RES") and
#cmd("DLBVOL=TK5DLB").* The defaults can be changed for every package of a
project with #cmd("target_volume") and #cmd("dlib_volume") in
#cmd("[smp]"). A volume the system does not have does not make the job fail:
it waits, and the console shows #cmd("IEF238D") and asks for a device name
or #cmd("CANCEL"). Reply #cmd("CANCEL"), correct the volume, and submit the
job again (_MBT Reference_, "The Volumes of the Allocation Job").

#idx("APF")#idx("IEAAPF00")
*A load library that must be APF-authorized goes on the volume of its APF
entry.* An entry in #cmd("SYS1.PARMLIB(IEAAPF00)") names a data set and a
volume, #cmd("dsname volser"). The library is authorized only on that
volume. The same name on another volume is a library that exists, holds the
modules, and is not authorized, and the installation does not say so: no
step fails, and a list of the members shows the modules. The program that
needs the authorization finds out when it runs. So read
the list before the allocation job runs:

- *The system has an entry for the library.* Set #cmd("TGTVOL") to its
  volume, on the #cmd("PROC") statement or on the #cmd("EXEC") statement
  (#cmd("//ALLOC   EXEC SMPALLOC,TGTVOL=WORK00")), or once for every
  package of the project with #cmd("target_volume") in #cmd("[smp]"). The
  job then allocates every target library there. A product whose libraries
  have entries on different volumes writes the volume of the one that
  differs into its #cmd("DD") statement in place of #cmd("&TGTVOL"). If
  that leaves a symbol on the #cmd("PROC") statement that no #cmd("DD") uses,
  remove it (@ug-package-upgrade).
- *The system has no entry yet.* Add one for the volume the job puts the
  library on, #cmd("TGTVOL"). MVS 3.8j reads the list at IPL, so the entry
  counts after the next IPL.

#idx("backup before an upgrade")
*Before an installation job that replaces a release*, take a copy of the
libraries of the product and of the SMP data sets, together. SMP cannot take
such an installation out again (@ug-package-restore).

*The installation job*, #var("name")#cmd("-")#var("version")#cmd("-inst.jcl"),
installs the product. The SMP steps run in order, and each is skipped when the
step it depends on failed:

#tab(caption: [The steps of the installation job])[
  #table(columns: (0.9in, 1fr),
    [Step], [What it does],
    [#cmd("DELOLD")], [deletes every data set the job receives into, the
      staging library and each text library, since TSO #cmd("RECEIVE") does
      not write into an existing data set.],
    [#cmd("RECV1")...], [receives each uploaded TRANSMIT file: the load
      modules into the staging library, by default
      #var("NAME")#cmd(".")#var("xxxx")#cmd("LOAD"), and each text library
      into its target.],
    [#cmd("RECV")], [receives the SYSMOD into SMP. It is part of the job,
      not a file of its own.],
    [#cmd("APPLYCHK")], [checks the installation without changing
      anything.],
    [#cmd("APPLY")], [copies the modules into the target library, and
      the elements of an element library into theirs.],
  )
] <ug-package-steps>

The job ends there, with return code 0 on a clean run. It leaves the staging
libraries in place, and its closing comment says how to go on. With
#cmd("[smp] accept_fmid = false") there is no accept job: the job holds a
#cmd("CLEANUP") step behind the #cmd("APPLY") that deletes the staging
libraries, and the level is never accepted.

*The accept job*, #var("name")#cmd("-")#var("version")#cmd("-accept.jcl"),
is the decision to keep the level. Until it has run, a #cmd("RESTORE") can
take the function out of the system again, but only after a first
installation: an installation that replaced an earlier release cannot be
restored (@ug-package-restore). The #cmd("ACCEPT") of the job copies the
modules into the distribution library and cannot be undone. Submit it after
an installation job whose
#cmd("APPLY CHECK") and #cmd("APPLY") ended with return code 0, or with 4 for
#cmd("HMA2461") (the upgrade of a predecessor) or #cmd("HMA4441") (a library of
#cmd("SRC") elements) alone, not after 8 or 12. Its first step,
#cmd("GUARD"), looks for the SYSMOD in the target zone. Only when it is
applied do the #cmd("ACCEPT") and the #cmd("CLEANUP") run\; otherwise
the job ends with return code 8 in the step #cmd("NOTAPPL") and nothing is
accepted or scratched:

#fig(caption: [The accept job after an installation job that ended with 12 at the #cmd("APPLYCHK")])[
  #screen(raw(read("../ex/ug-package/accept-unapplied.txt")))
] <ug-package-accept-unapplied>

The same happens when the installation job never ran, and after a
#cmd("RESTORE") has taken the function out. Behind a successful
#cmd("ACCEPT") the #cmd("CLEANUP") deletes the staging library, and those of
the element libraries. A failed #cmd("ACCEPT") leaves them in place, and the
job can be submitted again. It needs no editing.

The #cmd("GUARD") tests for the entry of the SYSMOD in the target zone, not
for its status text. A #cmd("RESTORE") that failed, for lack of the DD cards of
the #cmd("APPLY"), leaves the entry and the status #cmd("REC APP RES ERR"),
and the #cmd("GUARD") lets the job go on. It lets the job go on as well after
a #cmd("RESTORE") that SMP refused after an upgrade. The status is then still
#cmd("REC APP") (@ug-package-restore). Read the #cmd("RESTORE") output before
you submit the accept job.

Someone who never accepts keeps the staging libraries. The closing comment of
the installation job has the #cmd("DELETE") statements for them, to run with
IDCAMS.

#idx("SYSMOD")
The SYSMOD is a #cmd("++FUNCTION") with one #cmd("++MOD") per load module:

#fig(caption: [The SYSMOD of sums 1.0.0-dev])[
  #code(read("../ex/ug-package/sysmod.txt"))
] <ug-package-sysmod>

Its #cmd("++JCLIN") is a copy job, not a link-edit: SMP copies each module
as MBT linked it and does not bind it again. So every attribute set at the
link, such as #cmd("ac = 1"), the entry point and the aliases, survives the
installation. Aliases are carried as such on the #cmd("++MOD").

== Libraries Installed by SMP <ug-package-elements>

#idx("element library")
A library of members that SMP should know, such as REXX functions and
their sources, goes into the package as #cmd("[distribution.library.")#var("dir")#cmd("]")
with #cmd("element = \"MAC\"") (or #cmd("\"SRC\"") for sources). Every
file of the directory becomes a #cmd("++MAC") (or #cmd("++SRC")) of the
SYSMOD, and the jobs read each from the staging library of
its library through a #cmd("TXLIB") card of its own, in four steps. It
then has about as many DD cards per step as the library has members\: 235
for libraries of 114 and 121 members ran on MVS/CE and TK5.

The members are fixed 80, and nothing in the 80 columns is changed.
#cmd("mbt package") refuses a file with a line past column 80, with a
control character or a character that EBCDIC (CP037) has no equivalent for,
and names the file, the line and the column. Sequence numbers in
columns 73 to 80 are carried as they are.

#note[Before the first installation run the #cmd("LIST CDS") statements
#cmd("mbt package") prints on the target system. A name SMP already has as
the same type of element is silently not installed (#cmd("NOT SEL"), return
code 0). A #cmd("SRC") with the name of a load module makes SMP assemble the
member into that module, or end the #cmd("APPLY") at return code 12.]

A later version that leaves a member out removes it from the target library
and the distribution library when it installs, as for a load module.
The Reference has the rules in full (_MBT Reference_, "Libraries as SMP Elements").

== The Function Identifier <ug-package-fmid>

#idx("FMID")
Every release that SMP installs is a SYSMOD with a function identifier, the
FMID, seven characters: #cmd("T"), three letters for the product, and
three digits for the version. #cmd("[smp] prefix") gives the first four,
and MBT derives the rest from the version:

#tab(caption: [FMIDs derived from the version])[
  #table(columns: (1in, 1.2in, 1fr),
    [Version], [#cmd("fmid")], [#cmd("delete")],
    [1.3.0], [#cmd("TSUM130")], [#cmd("TSUM120")],
    [1.4.0], [#cmd("TSUM140")], [#cmd("TSUM130")],
    [2.0.0], [#cmd("TSUM200")], [must be given],
  )
] <ug-package-fmid-tab>

#deflist(width: 1.2in,
  [*One per minor.*], [The FMID is the release's major and minor version,
    and a #cmd("0"). A patch release is meant to become a PTF against its
    minor's FMID, which MBT does not build yet. Until it does, a patch
    release needs an explicit #cmd("fmid"), such as #cmd("TSUM141") for
    1.4.1, *and an explicit #cmd("delete")*, here #cmd("[\"TSUM140\"]"):
    a SYSMOD that replaces nothing does not own the modules it ships
    (@ug-package-check). MBT cannot tell a patch from a first level, so an
    explicit #cmd("fmid") without #cmd("delete") is an error\; a product's
    first level writes #cmd("delete = []"). MBT refuses to spend the
    minor's identifier a second time.],
  [*Each release replaces its predecessor.*], [#cmd("delete") names the
    FMID the release replaces. With a derived FMID it is the previous
    minor by default. A release x.0.0 has no previous minor to derive, so
    it names it, or writes #cmd("delete = []") for a product's first
    level, as #cmd("sums") does.],
  [*After a patch release, name it.*], [When 1.4.1 was released as
    #cmd("TSUM141"), that SYSMOD owns the modules, and 1.5.0 must delete
    #cmd("TSUM141"), not the derived #cmd("TSUM140"). MBT refuses to
    package 1.5.0 with a derived #cmd("delete") when the repository has a
    tag of a 1.4 patch release, and asks for an explicit one.],
  [*No digit above 9.*], [There is no room for two: at patch 9 the next
    release is a new minor, at minor 9 a new major.],
  [*When it is checked.*], [A missing #cmd("delete") for x.0.0 or beside
    an explicit #cmd("fmid"), and a digit above 9, make the project file
    invalid: every command stops, even
    #cmd("mbt build"). A patch release without an explicit #cmd("fmid")
    stops #cmd("mbt package") and #cmd("mbt release") for a final
    version\; a prerelease without an explicit #cmd("fmid") stops
    #cmd("mbt package") and #cmd("mbt dist") too (@ug-package-prerelease).
    The check for a released patch tag needs the repository's tags, which a
    shallow CI checkout does not have: it takes effect where a release is
    prepared, on the workstation.],
  [*Every FMID once.*], [An identifier that was installed anywhere, even
    on a test system, is spent. Never give it to another release.],
)

#cmd("T") keeps the identifiers out of IBM's, which on MVS 3.8j begin with
#cmd("E"). Before a new prefix is taken into use, check on the systems it
will be installed on that no SYSMOD of that name exists
(@ug-package-check).

== Prereleases and Throwaway Identifiers <ug-package-prerelease>

#idx("prerelease", "SMP package")#idx("FMID", "throwaway")
A prerelease has no identifier of its own to derive. The identifier derived
from #cmd("1.4.0-dev") is #cmd("TSUM140"), that of the release 1.4.0.
Installing the prerelease build would spend it, and the release could no
longer be installed under it on that system. The build would also own the
modules, so that a patch release of the previous minor, shipped under an
identifier of its own, installs nothing, with return code 0
(@ug-package-check). So #cmd("mbt package") refuses a prerelease whose
#cmd("[smp]") gives no #cmd("fmid"). With the project of @ug-package-toml
and #cmd("prefix = \"TSUM\"") in place of the #cmd("fmid"):

#fig(caption: [A prerelease without a throwaway identifier])[
  #screen(raw(read("../ex/ug-package/prerelease.txt")))
] <ug-package-prerelease-run>

The load modules and the library archive are written, the installation
package is not, and the return code is 2. #cmd("mbt dist") refuses the same
way. A project with #cmd("[distribution]") that has no #cmd("[smp]")
#cmd("fmid") must therefore set one before its first prerelease can be
packaged: a *throwaway identifier*, one that no release will carry, and a
#cmd("delete"), which an explicit #cmd("fmid") always needs. @ug-package-toml
shows both, with #cmd("delete = []") because the build replaces nothing.

#deflist(width: 1.2in,
  [*Any seven characters.*], [MBT checks that the identifier is a letter
    and six letters or digits, and no more. It does not check that it is
    not the release's: #cmd("fmid = \"TSUM100\"") on #cmd("1.0.0-dev") is
    accepted, and has the consequences above. Choose one that no release
    will carry, for example under a prefix that no product uses.],
  [*Spent once installed.*], [A throwaway identifier that was installed
    anywhere is spent like any other (@ug-package-fmid).],
  [*On a system that has the product.*], [A SYSMOD that replaces nothing does
    not own the modules the product already has, so its elements come back
    #cmd("NOT SEL") with return code 0. Give the modules of the throwaway
    build names the product does not use, or install on a system without
    the product. Naming the product's identifier in #cmd("delete") would
    delete the installed level's modules.],
  [*Before the release.*], [MBT does not notice a throwaway identifier at a
    release: #cmd("1.0.0") with an explicit #cmd("fmid") is packaged under
    it, without a warning. Remove #cmd("fmid") from #cmd("[smp]"), put the
    #cmd("prefix") back, and name the throwaway identifier in #cmd("delete")
    next to the previous minor's, before #cmd("mbt release") (@ug-release).
    A #cmd("delete") that is set replaces the derived one. Without the
    throwaway identifier in it, a system that carries the throwaway build
    gets a release that installs nothing, or that stands beside the build,
    and no step fails\; the Reference describes both (_MBT Reference_,
    "Replacing a Throwaway Installation").],
)

== Upgrading an Installation <ug-package-upgrade>

#idx("SMP", "DELETE")
A release whose SYSMOD names its predecessor in #cmd("delete") upgrades an
installation in one run of the installation job. SMP deletes the predecessor's modules
from the target library, copies the new ones in, and records the new FMID
as their owner. The #cmd("APPLY") then ends with return code 4, with the
message #cmd("HMA2461") that the deleted SYSMOD has no backup: that is
expected, and the job goes on. The #cmd("ACCEPT") of the accept job does the
same in the distribution library.

*SMP cannot take an upgrade out again*: it refuses the #cmd("RESTORE")
(@ug-package-restore). Before you submit the installation job, take a copy of
the libraries of the product and of the SMP data sets, together.

The predecessor's identifier stays in the SMP inventory as a deleted
SYSMOD: #cmd("LIST") shows it with #cmd("DELBY") naming the release that
replaced it. It remains spent.

Text libraries shipped with #cmd("[distribution.library]") are received
afresh on every installation, by design: a shipped library belongs to the
product and is replaced with it. Changes made to it on the system are lost,
so change a copy, in a library of your own.

#idx("predecessor")
*A release that gives a library another DD name* needs one more thing from the
job. SMP finds the predecessor's elements by the DD name it recorded, so the
job must define that name for the old data set. Without it the upgrade
fails (#cmd("HMA2832"), return code 12), or, if the old name is #cmd("LINKLIB"),
it silently deletes from #cmd("SYS1.LINKLIB") and leaves the old library
populated. List the old libraries in the one release that moves them. The
new level installs into a library of its own name, the old one stays where
it is:

```
[smp]
target    = "ABC.ABCLINK"
target_dd = "ABCLINK"

[smp.predecessor]
LINKLIB = "ABC.LINKLIB"
```

MBT adds the cards to the installation job and to the accept job (_MBT
Reference_, "Moving a Library to Another DD Name"). The release after that removes the table.
Keeping the data set name and changing only the DD name works as well, and
the line for the old DD name is required there too: the delete of the
predecessor runs before the new modules are copied, so the new level's
modules stay and the ones it no longer has are deleted.

With a library of its own name, the new library does not exist yet. The
allocation job of the release would
also allocate the libraries that do, and fails on them. Submit a job of your
own instead, with one #cmd("IEFBR14") step and the #cmd("DD") statement of the
new library taken from the allocation job, its volume written out.

If you cut the allocation job down instead, take two things out of it: the
#cmd("DD") statements of the libraries that exist, and every symbol on the
#cmd("PROC") statement that no remaining #cmd("DD") uses. MVS 3.8j does not
ignore an unused symbol, it ends the job. The generated job of a product
whose target library is new and whose distribution library exists has
#cmd("PROC TGTVOL=MVSRES,DLBVOL=SMP000") on its #cmd("PROC") statement. The
job cut down to the new target library keeps the one symbol its #cmd("DD")
uses:

```
//SMPALLOC PROC TGTVOL=MVSRES
//ALLOC   EXEC PGM=IEFBR14
//ABCLINK  DD  DSN=ABC.ABCLINK,DISP=(NEW,CATLG,DELETE),
//            UNIT=SYSDA,VOL=SER=&TGTVOL,SPACE=(CYL,(5,2,20)),
//            DCB=(DSORG=PO,RECFM=U,BLKSIZE=15040)
//        PEND
//ALLOC   EXEC SMPALLOC
```

Left on the #cmd("PROC") statement, #cmd("DLBVOL") is a symbol that no
statement uses, and the system rejects the job before it runs
(@ug-package-unused). It works the other way round as well: a job cut down
to the distribution library alone loses #cmd("TGTVOL").

#fig(caption: [An allocation job with a symbol that no DD uses])[
  #screen(raw(read("../ex/ug-package/alloc-unused.txt")))
] <ug-package-unused>

#idx("APF")
Two things an upgrade does not do:

- *It does not touch the predecessor's data sets.* SMP records the DD name
  a module was installed through, not the data set behind it. A product
  whose library names changed between two releases leaves the old library
  in place, populated and, if it was, APF-authorized. Changing the
  #cmd("STEPLIB") of the started task and the APF list to the new library,
  and scratching the old one, are then part of the upgrade, not tidying up:
  without them the old program keeps running.
- *It does not change the APF list.* An APF entry names a data set and its
  volume. A library that is on another volume than its entry says is not
  authorized (@ug-package-jobs describes how to put the new library on the
  volume of its entry).

#idx("prerequisite")
*A required version of another product* does not belong into the SYSMOD.
SMP's #cmd("REQ") demands that every SYSMOD it names is installed at once,
so it can name only exactly one level of another product and has no way to
say "this level or a later one". Leave #cmd("[smp] prereq") empty, its
default, and say in the README which versions of other products the
release needs.

*A usermod the product cannot run without* is the exception. Name it in
#cmd("[smp] prereq") and the #cmd("APPLY CHECK") and the #cmd("APPLY") refuse
to install without it. SMP checks the requisite again at #cmd("ACCEPT"), and a
usermod that is applied but can never be accepted would fail that step on
every system. So with #cmd("prereq") the #cmd("ACCEPT") of the accept job
bypasses the requisite check, for the product's own SYSMOD only. The accept
job ends with return code 4 and #cmd("--- ") #var("id") #cmd(" REQ BYPASSED")
for each prerequisite: that is expected, and the header of the job says so
(_MBT Reference_, "A Prerequisite That Cannot Be Accepted").

== Taking an Installation Out <ug-package-restore>

#idx("SMP", "RESTORE")#idx("RESTORE")
Whether #cmd("RESTORE") can take an installation out again depends on what
the #cmd("APPLY") of the installation job did.

*After a first installation*, one that replaced no earlier level, a
#cmd("RESTORE") works as long as the accept job has not run. It is an SMP step
with the DD cards of the #cmd("APPLY") step, which you copy from the
installation job. For #cmd("sums"):

#fig(caption: [A job that restores sums after its first installation])[
  #code(read("../ex/ug-package/restore-job.txt"))
] <ug-package-restore-job>

#fig(caption: [The restore after a first installation])[
  #screen(raw(read("../ex/ug-package/restore-first.txt")))
] <ug-package-restore-first>

SMP deletes the modules from the target library. It removes the received
SYSMOD as well, so there is nothing to #cmd("REJECT"), and the installation
job can be submitted again.

#idx("HMA2452")#idx("HMA3703")#idx("RESTORE", "after an upgrade")
*After an upgrade there is no #cmd("RESTORE").* If the #cmd("APPLY") replaced
an earlier release, one that #cmd("delete") names, SMP refuses the statement,
whether that release was accepted or not. The step ends with condition
code 12. Here #cmd("sums") 1.1.0-dev, identifier #cmd("TTST110"), had
replaced #cmd("TTST100"):

#fig(caption: [The restore refused after an upgrade])[
  #screen(raw(read("../ex/ug-package/restore-refused.txt")))
] <ug-package-restore-refused>

The refused #cmd("RESTORE") changes nothing. The new level stays applied
(#cmd("REC APP") in #cmd("LIST CDS")), its modules stay in the target library,
and the accept job can be submitted as before.

So the way back to the old release is the copy of the libraries and the SMP
data sets that was taken before the installation job. Putting such a copy back
has not been tried. MBT 3.2.0 and earlier write installation and accept jobs
that do not name this limit, so say it in the installation guide of your
product.

== Checking an Installation <ug-package-check>

#idx("SMP", "checking")
*Check every installation by the content of the target library, not by the
return codes.* SMP gives a module to the SYSMOD that owns its name. A
SYSMOD that does not own a module it ships cannot install it: SMP marks the
element #cmd("NOT SEL"), copies nothing, and every step still ends with
return code 0. The message that shows a module was really installed is

```
HMA2380 COPY SUCCESSFUL - MOD=SUMS - LMOD=SUMS - LIBRARY=LINKLIB
```

and the check that cannot be fooled is a list of the members of the target
library. After an upgrade of a server, check also that the server that is
running is the new level, for example by the version it reports when it
starts.

#idx("SMP", "LIST")
Whether an FMID is already known to a system is shown by #cmd("LIST"),
with the zone named:

```
//LIST     EXEC SMPAPP
//SMPCNTL  DD  *
 LIST CDS SYSMOD(TSUM130) .
/*
```

Return code 4 and an empty list mean the identifier is free. A list that
shows only #cmd("TYPE = FUNCTION") and #cmd("DELBY") is a deleted
predecessor, which answers with return code 0 and is spent. #cmd("CDS")
lists what is applied, #cmd("ACDS") what is accepted\; check both.

== Changing the Package Alone: mbt dist <ug-package-dist>

#idx("mbt dist")
#cmd("mbt dist") writes the installation package again from the load
modules already in #cmd("dist/"), without building. It is for a change to
the package itself, such as a new README or another data set name.

== Submitting the Jobs Again <ug-package-again>

#idx("allocation job", "second run")#idx("installation job", "second run")
Both jobs end with an error when they are submitted a second time, and do
not change the system. The listings come from a run on MVS/CE with the
libraries and the SYSMOD of a BREXX/370 3.0.0 package. TK5 gives the same.

*The allocation job* starts with a step #cmd("CHECK") that looks every
library it would allocate up in the catalog. If one is cataloged, the step
ends with return code 8, the allocation step is not run, and the job ends
with 8. The listing shows the libraries it found:

#fig(caption: [The allocation job, submitted again])[
  #screen(raw(read("../ex/ug-package/alloc-again.txt")))
] <ug-package-alloc-again>

The catalog is asked, not the volume. A second run with other volumes, for
example after the defaults were changed, ends the same way. Delete the
libraries first if they are to be allocated again, or take other names (_MBT
Reference_, "The Allocation Job, Submitted Again").

*The installation job* ends with return code 8 when the SYSMOD is already
received, because the #cmd("RECV") ends with 8 (#cmd("HMA3862")). Each SMP
step names every SMP step before it, so the #cmd("APPLYCHK") and the
#cmd("APPLY") are not run behind it:

#fig(caption: [The installation job, submitted a second time])[
  #screen(raw(read("../ex/ug-package/inst-again.txt")))
] <ug-package-inst-again>

The SYSMOD has to be taken out before the job is submitted again. A SYSMOD
that is only received is taken out with an SMP step that has the DD cards of
the #cmd("APPLY") and the statement #cmd("REJECT S(")#var("fmid")#cmd(") .")\;
one that is applied and not accepted after a first installation, with
#cmd("RESTORE S(")#var("fmid")#cmd(") .") in the same way. The job then runs
through as on the first day. An installation that replaced an earlier release
cannot be restored, and the new level stays installed
(@ug-package-restore).

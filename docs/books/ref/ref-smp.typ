#import "../bookmaster/bookmaster.typ": *

= The SMP Package <ref-smp>

#idx("SMP", "package")
With #cmd("[distribution]") and #cmd("[smp]") (@ref-toml-smp),
#cmd("mbt package") writes an installation package. #var("n") is the project
name, #var("v") the version, #var("NAME") the name in upper case, #var("P4")
its first four characters.

== Contents <ref-smp-contents>

#var("n")#cmd("-")#var("v")#cmd("-dist.zip") and #cmd("-dist.tar.gz") hold
one directory #var("n")#cmd("-")#var("v")#cmd("/") with:

#table(columns: (2.6in, 1fr),
  [File], [Contents],
  [#cmd("README.md")], [#cmd("[distribution] readme").],
  [#var("n")#cmd("-")#var("v")#cmd("-load.xmit")], [the load modules: a
    TSO TRANSMIT file of a load library. A module shipped as source
    (@ref-smp-system) is not in it.],
  [#var("n")#cmd("-")#var("v")#cmd("-")#var("q")#cmd(".xmit")], [one per
    #cmd("[distribution.library.")#var("dir")#cmd("]"): a TRANSMIT file of a
    text library, #var("q") the DD name of its target (its last qualifier,
    @ref-smp-ddnames) in lower case.],
  [#var("n")#cmd("-")#var("v")#cmd("-alloc.jcl")], [the allocation job.],
  [#var("n")#cmd("-")#var("v")#cmd("-inst.jcl")], [the installation job,
    with the SYSMOD inline, and the source of a module shipped as source.
    It ends after the #cmd("APPLY").],
  [#var("n")#cmd("-")#var("v")#cmd("-accept.jcl")], [the accept job:
    #cmd("GUARD"), #cmd("ACCEPT") and #cmd("CLEANUP") (@ref-smp-accept). Not written with
    #cmd("accept_fmid = false").],
  [#cmd("extra") files], [under their own names.],
)

== Data Sets <ref-smp-datasets>

#table(columns: (1.4in, 1.9in, 1fr),
  [Data set], [Default], [Role],
  [staging], [#var("NAME")#cmd(".")#var("P4")#cmd("LOAD") (#cmd("lklib"))],
    [the load modules are received into it\; the #cmd("LKLIB") of the
    #cmd("++MOD")s. Deleted by the accept job, or by hand
    (@ref-smp-accept).],
  [target], [#var("NAME")#cmd(".LINKLIB") (#cmd("target"))], [the
    installed modules.],
  [distribution], [#var("NAME")#cmd(".A")#var("P4")#cmd("LOD")
    (#cmd("distlib"))], [the accepted modules.],
  [text library], [#var("NAME")#cmd(".")#var("DIR")], [received with TSO
    #cmd("RECEIVE"), outside SMP.],
  [element library], [#var("NAME")#cmd(".")#var("DIR") (#cmd("target")),
    #cmd("A") before its last qualifier (#cmd("distlib")), #cmd("T")
    before it (#cmd("stage"))], [a library with #cmd("element"): the
    members are received into the staging library, SMP installs each one
    into the target and distribution libraries (@ref-smp-elements).],
)

The DD name of each data set in the jobs and the SYSMOD is its last
qualifier, unless a key gives it another (@ref-smp-ddnames). No two of them
may share one, and none may be #cmd("SMPTLIB"). Data set names are at most
44 characters. #cmd("@VRM@") in a name is replaced by the version qualifier.

*Text libraries* are made from the regular files directly in #var("DIR"),
not from subdirectories or files whose name begins with a period. Each file
is a member and needs a valid member name\; an empty directory is an
error. In their text, #cmd("@LINKLIB@"), #cmd("@VRM@"), #cmd("@VERSION@"),
#cmd("@FMID@") and #cmd("@")#var("dd")#cmd("@") (the DD name of each
library's target, @ref-smp-ddnames) are replaced by the values of the
release.

The allocation job allocates the target and distribution libraries,
#cmd("RECFM=U"), #cmd("BLKSIZE=15040"), in cylinders, and never deletes
them. A first step, #cmd("CHECK"), looks each of them up in the catalog and
ends with return code 8 if one is cataloged: the allocation step does not run
then (@ref-smp-alloc-again). The target and distribution library of an element library are
allocated by it as well, fixed 80, #cmd("BLKSIZE=3120"), sized for the
first version twice over, with a directory of at least 20 blocks. Every one
of them is allocated on a volume of the job's choosing (@ref-smp-volumes).

== The Volumes of the Allocation Job <ref-smp-volumes>

#idx("TGTVOL")
#idx("DLBVOL")
The allocation job is an in-stream procedure, #cmd("SMPALLOC"), called by one
step. Its two symbolic parameters name the volumes, and each library is
allocated with #cmd("UNIT=SYSDA,VOL=SER=&TGTVOL") or
#cmd("UNIT=SYSDA,VOL=SER=&DLBVOL"). No library of the package is allocated
without a volume.

#table(columns: (0.9in, 1.1in, 1fr),
  [Symbolic], [Default], [Used for],
  [#cmd("TGTVOL")], [#cmd("MVSRES")], [every target library: the one the load
    modules are installed into, and those of an element library.],
  [#cmd("DLBVOL")], [#cmd("SMP000")], [every distribution library.],
)

The defaults come from #cmd("target_volume") and #cmd("dlib_volume") of
#cmd("[smp]") (@ref-toml-smp), and are the volumes of an MVS/CE system. The
operator changes them in the job, either on the #cmd("PROC") statement or
on the #cmd("EXEC") statement:

```
//ALLOC   EXEC SMPALLOC,TGTVOL=TK5RES,DLBVOL=TK5DLB
```

*On TK5, set #cmd("TGTVOL=TK5RES") and #cmd("DLBVOL=TK5DLB").* The defaults
are those of MVS/CE, and a job that keeps them on TK5 is held (see the last
row of the table below).

What the system does was measured on MVS/CE and on TK5, each in a container
of its own, with a job that allocates four libraries (two target, two
distribution):

#table(columns: (1.4in, 1fr),
  [Case], [Result],
  [MVS/CE, defaults], [Return code 0. #cmd("IEF285I") shows
    #cmd("VOL SER NOS= MVSRES") for the two target libraries and
    #cmd("SMP000") for the two distribution libraries. The VTOCs of the two
    volumes list each library once, on that volume, and not on the other.],
  [TK5, #cmd("TGTVOL=TK5RES"), #cmd("DLBVOL=TK5DLB")], [Return code 0, the
    same check with #cmd("TK5RES") and #cmd("TK5DLB").],
  [A volume the system does not have (MVS/CE: #cmd("TGTVOL=NOVOL1"); TK5: the
    defaults)], [The job does not end, and no return code comes. It is held
    while the system allocates the data sets of the step, and the console shows
    #cmd("IEF244I ... UNABLE TO ALLOCATE 1 UNIT(S)") (#cmd("2 UNIT(S)") on
    TK5 with the defaults, where both volumes are missing),
    #cmd("IEF489I ... 1 UNIT(S) NEEDED FOR LINKLIB") and
    #cmd("*00 IEF238D ... REPLY DEVICE NAME OR 'CANCEL'"). Reply
    #cmd("R 00,CANCEL"): the job ends with #cmd("IEF251I ... JOB CANCELLED"),
    the step is not executed, and no library of the job remains (a library
    already allocated on the other volume is deleted, #cmd("IEF285I ... DELETED")).],
)

The held job is what a wrong volume looks like, so the operator who sees an
allocation job that does not end looks at the console first. Submit the job
again with the volumes corrected.

The job has no step that deletes a library (see above), so it does not
move one that exists to another volume.

=== The Allocation Job, Submitted Again <ref-smp-alloc-again>

#idx("allocation job", "second run")
#idx("CHECK")
The #cmd("CHECK") step is IDCAMS with one #cmd("LISTCAT ENTRIES(")#var("dsn")#cmd(")")
for each library the job allocates, each followed by
#cmd("IF LASTCC = 0 THEN SET MAXCC = 8"). A name that is not in the catalog
ends the #cmd("LISTCAT") with 4, which the last statement of the step turns
into 0\; a name that is cataloged, on any volume, makes the step end with 8.
The allocation step carries #cmd("COND=(0,NE,CHECK)") and is not run behind
it. The job ends with return code 8, and the listing shows the libraries
found. Nothing is allocated, and no #cmd("IEF287I ... NOT CATLGD 2") is
left behind.

The catalog is asked, not the volume, so the check holds when the second run
names other volumes than the first: that is the case in which the
allocation alone ended with return code 0 and an uncataloged duplicate.
The check works the same on MVS/CE and on TK5 (measured with the libraries
of a BREXX/370 3.0.0 package: first run #cmd("CHECK") 0 and
#cmd("ALLOC") 0\; second run on the same volumes #cmd("CHECK") 8,
#cmd("ALLOC") not run, job 8). With #cmd("TGTVOL") changed for the second run
it was measured on TK5: the same result, and no #cmd("IEF287I"). To allocate
again, delete the libraries first, or take other names.

Free space, measured on a fresh MVS/CE container, before the job:
#cmd("MVSRES") 276 cylinders, #cmd("SMP000") 158 cylinders and 26 tracks. A
target or distribution library of the load modules takes 5 cylinders as its
primary space (secondary 2), so the job above takes 10 cylinders of each
volume. The load library of a package of the size of
BREXX/370 3.0.0 needs 7 to 8 cylinders on each side, which fits.

=== The Volume and the APF List <ref-smp-apf>

#idx("APF")#idx("IEAAPF00")
An entry in #cmd("SYS1.PARMLIB(IEAAPF00)") of MVS 3.8j is
#cmd("dsname volser"): it names a data set together with its volume, and
authorizes it there. A library of the same name on another volume is not authorized. The
allocation job does not read the list, does not compare the volume with it
and does not say if they differ: the volume of a library is whatever
#cmd("TGTVOL") (or the volume written into its #cmd("DD")) says. Where the
library is APF-listed, the volume of the entry decides:

#tab(caption: [Setting the volume of a library with an APF entry])[
  #table(columns: (1.9in, 1fr),
    [Where], [Effect],
    [#cmd("target_volume") in #cmd("[smp]")], [The default of #cmd("TGTVOL"),
      written into the #cmd("PROC") statement when #cmd("mbt package") or
      #cmd("mbt dist") renders the job. Every package of the project gets it.],
    [#cmd("PROC") statement of the job], [Changes the default for this run
      of the job, if the package is already written.],
    [#cmd("EXEC SMPALLOC,TGTVOL=") #var("volser")], [The same, on the
      #cmd("EXEC") statement.],
    [#cmd("VOL=SER=") #var("volser") in a #cmd("DD")], [For one library,
      when the target libraries of the product have entries on different
      volumes. If no #cmd("DD") uses #cmd("TGTVOL") then, it leaves the
      #cmd("PROC") statement as well (see below).],
  )
]

The list is read at IPL. A library that has no entry yet gets one that names
the volume #cmd("TGTVOL") puts it on, and counts as authorized after the
next IPL.

*A symbol that no DD uses.* Taking a #cmd("DD") statement out of the job,
for a library that exists, can leave #cmd("TGTVOL") or #cmd("DLBVOL") on the
#cmd("PROC") statement with nothing that uses it. MVS 3.8j does not ignore
the symbol: the job does not run, with #cmd("IEF452I JOB NOT RUN - JCL ERROR")
and #cmd("IEF657I SYMBOL NOT DEFINED IN PROCEDURE") (measured on MVS/CE
with #cmd("DLBVOL"), and with #cmd("TGTVOL") left behind a job of one
distribution library). The symbol goes from the #cmd("PROC") statement with
its #cmd("DD") (_MBT User's Guide_, "Upgrading an Installation").

== DD Names <ref-smp-ddnames>

#idx("DD name")
#idx("target_dd")
#idx("distlib_dd")
#idx("lklib_dd")
SMP addresses a library by DD name, and stores that name with every element
it installs. Left alone, mbt uses the last qualifier of the data set name,
and for #var("NAME")#cmd(".LINKLIB") or #var("NAME")#cmd(".SAMPLIB") that
is #cmd("LINKLIB") or #cmd("SAMPLIB"): the DD names of #cmd("SYS1.LINKLIB")
and #cmd("SYS1.SAMPLIB") in the SMP procedures. The installation job
overrides the procedure's DD with the product's library, so the installation
works\; but
the element is recorded under #cmd("LINKLIB"), and a later SYSMOD or
restore run with the standard procedure resolves that name to the system
library and writes there.

Each library SMP installs into can have a DD name of its own:

#table(columns: (2.2in, 1fr),
  [Key], [Library],
  [#cmd("[smp] lklib_dd"), #cmd("target_dd"), #cmd("distlib_dd")], [the
    staging, target and distribution library of the load modules.],
  [#cmd("[distribution.library.")#var("DIR")#cmd("] target_dd"),
   #cmd("distlib_dd")], [the target and distribution library of an element
    library (@ref-toml-distlib). A text library is not touched by SMP and has
    no DD name to set.],
)

The name is 1 to 8 characters, #cmd("A")-#cmd("Z"), #cmd("0")-#cmd("9"),
#cmd("@"), #cmd("#") and #cmd("$"), not starting with a digit\; lower case
is made upper case. It is used wherever the last qualifier was: the
#cmd("DISTLIB"), #cmd("SYSLIB") and #cmd("LKLIB") operands of the
#cmd("++MOD"), #cmd("++MAC") and #cmd("++SRC") statements, the
#cmd("COPYLOAD") step of the JCLIN, the DD cards of the APPLY CHECK, APPLY
and ACCEPT steps, the #cmd("INDSN") of each #cmd("RECEIVE") (its data set
name ends in the DD name), the allocation job, the name of the TRANSMIT file
of an element library (#var("q") in @ref-smp-contents), and the
#cmd("@")#var("dd")#cmd("@") placeholder of the text in a library. A library
without a key keeps its last qualifier.

#cmd("mbt package") checks the names against the DDs of the SMPAPP
procedures of MVS/CE and TK5 (measured with HMASMP level 04.48), the DDs SMP
reads by name (#cmd("SMP...")) and those JCL gives a meaning
(#cmd("JOBLIB"), #cmd("STEPLIB"), #cmd("JOBCAT"), #cmd("STEPCAT"),
#cmd("SYS...")):

- a name given with a key that is one of them is an error. The library would
  replace the system library of that name in the step, and SMP would store
  the name with every element.
- the last qualifier of a load library or an element library, when no key
  was given, that is one of them is a warning (#cmd("[mbt] WARNING:")) and
  the package is built as before. This is the case for the default target
  library #var("NAME")#cmd(".LINKLIB"). The default distribution library of an
  element library does it as well when its target is, for example,
  #cmd("MACLIB") or #cmd("SAMPLIB"): #cmd("AMACLIB") and #cmd("ASAMPLIB") are
  distribution libraries of MVS/CE. #cmd("SMPTLIB") is an error either way.

*On purpose: a module in a system library.* The one place a procedure's DD
name is right is a module that belongs in the system library itself:
#cmd("[module.")#var("NAME")#cmd(".smp] syslib") and #cmd("distlib")
(@ref-toml-module-smp) name #cmd("LPALIB") and #cmd("AOST4"), for example,
and the module is recorded under them, as IBM's own modules are
(@ref-smp-system). They are checked against a list of their own, and a
product library may still not use them.

Changing the DD name of a library that is already installed does not move
the elements SMP has recorded: they stay under the old name. Choose the
names before the first install. A release that has to move a library
anyway carries the old name for its #cmd("DELETE") (@ref-smp-move).

== Moving a Library to Another DD Name <ref-smp-move>

#idx("predecessor")
#idx("DELETE")
The #cmd("++VER ... DELETE(") #var("old") #cmd(")") of a release asks SMP to
delete the elements of the level it replaces. SMP finds them by the DD name
recorded with each element, and resolves that name in the step of the job
that runs the #cmd("APPLY"), not in the data set the element was written to.
If the new level's library has another DD name than the old one, the job
needs a card for the old name, or the delete looks in the wrong place:

- The old name is not defined in the step: #cmd("APPLY CHECK") ends with
  return code 12 and #cmd("HMA2832 ") #var("dd") #cmd(" DDCARD MISSING"), or
  the #cmd("APPLY") passes and the #cmd("ACCEPT") fails with
  #cmd("HMA2833") and #cmd("HMA3020 ... DELETE PROCESSING FAILURE").
- The old name is a DD of the SMP procedures, in practice #cmd("LINKLIB"):
  nothing fails. The procedure resolves #cmd("LINKLIB") to
  #cmd("SYS1.LINKLIB"), #cmd("HMA2240") reports the delete as successful, and
  it removes a module of that name from the system library. The old product
  library keeps its modules.

#cmd("[smp.predecessor]") gives the job those cards. One line for each library
whose DD name changes, written as the card it becomes. The old library is a
data set of its own; the new level gets another one:

```
[smp]
prefix    = "TABC"
target    = "ABC.ABCLINK"
target_dd = "ABCLINK"

[smp.predecessor]
LINKLIB = "ABC.LINKLIB"
```

The jobs then carry #cmd("//HMASMP.LINKLIB DD DISP=SHR,DSN=ABC.LINKLIB") in
the DD block of the #cmd("APPLYCHK"), #cmd("APPLY") and #cmd("ACCEPT") steps
(the last is in the accept job), in the order the SMPAPP procedure requires: a DD of the procedure, such as
#cmd("LINKLIB"), comes before every other card, or the procedure's own wins
without a message. The cards of the new level follow it. A library whose DD
name and data set stay the same needs no line; a line for it is accepted and
the card is written once. List the target library and the distribution
library of the load modules, and the target and distribution library of each
element library, whenever the old level used another DD name for it.

*The same data set name under another DD name* is supported. A new level
that installs into #cmd("ABC.LINKLIB") through #cmd("ABCLINK"), while the
table names #cmd("LINKLIB = \"ABC.LINKLIB\""), gets both cards, for one data
set. Measured on TK5 with the cards in the job: SMP runs the delete of the
predecessor before it copies the new modules, so a module the new level
writes stays, and a module the new level no longer has is deleted. The card
for the old name is required here too. Without it the delete does not reach
the library: for #cmd("LINKLIB") it removes a module from
#cmd("SYS1.LINKLIB") and leaves the old copy in the product library, and a
module the new level no longer has stays behind as an orphan.

When the new level gets a data set of its own, as in the example, that
library does not exist when the upgrade starts; the guide says how to
allocate it (_MBT User's Guide_, "Upgrading an Installation").

#cmd("mbt package") checks the table:

- the DD name is valid, as for #cmd("target_dd"), and not one SMP or JCL reads
  by name (#cmd("SMP..."), #cmd("SYS..."), #cmd("...PRINT"), #cmd("JOBLIB"),
  #cmd("STEPLIB"), #cmd("JOBCAT"), #cmd("STEPCAT")). A DD of the procedures
  that is a library, #cmd("LINKLIB") for one, is allowed here: it is the case
  the table is for.
- the data set name is valid and written out. #cmd("@VRM@") stands for the
  version of the level being packaged, not of its predecessor, and is refused.
- #cmd("delete") is not empty. Without a deleted level nothing reads the cards.
- a DD name that the new level uses as well must name the same data set. The
  card is then written once. Another data set is refused: one DD name cannot
  name two data sets in a step, and the delete would land in the new library.
- a TXLIB card of an element never takes a name of the table.

Only the release that moves the library carries the table. The release after
it deletes a level that was already installed through the new DD name, and
the table is removed again.

== The Installation Job <ref-smp-job>

#table(columns: (1.1in, 1fr),
  [Step], [Action],
  [#cmd("DELOLD")], [IDCAMS: deletes the staging library and every text
    library\; #cmd("SET MAXCC=0").],
  [#cmd("RECV")#var("n")], [IKJEFT01: #cmd("RECEIVE INDSN(...)
    DATASET(...)") for each TRANSMIT file. The names to edit are marked
    #cmd("CHANGE.ME"). Each #cmd("RECEIVE") also carries a commented
    #cmd("VOLUME('CHANGE.ME')") line: harmless as shipped (TK5), to be
    uncommented and given a volume where #cmd("RECEIVE") needs one (usually
    MVS/CE, #cmd("PUB000") on a stock system).],
  [#cmd("GENER1")], [only with a module shipped as source
    (@ref-smp-system): IEBGENER writes the SYSMOD, inline in the job
    (#cmd("DD DATA,DLM=@@")), to the temporary data set #cmd("&&MCS"), if
    the last #cmd("RECV")#var("n") ended with 0.],
  [#cmd("ASSEM")], [only with a module shipped as source: IFOX00 assembles
    its source, inline in the job, against #cmd("SYS1.MACLIB") and
    #cmd("SYS1.AMODGEN"), and appends the object deck to #cmd("&&MCS")
    (#cmd("SYSGO DISP=(MOD,PASS)")), if #cmd("GENER1") ended with 0.],
  [#cmd("RECV")], [SMP #cmd("RESETRC") and #cmd("RECEIVE SELECT(")#var("fmid")#cmd(")")
    of the SYSMOD, inline in the job (#cmd("DD DATA,DLM=@@")), if the last
    #cmd("RECV")#var("n") ended with 0. With a module shipped as source the
    SYSMOD is read from #cmd("&&MCS"), and the step also needs
    #cmd("GENER1") and #cmd("ASSEM") to have ended with 0.],
  [#cmd("APPLYCHK")], [#cmd("APPLY CHECK"), if the last #cmd("RECV")#var("n"),
    #cmd("GENER1") and #cmd("ASSEM") (where the job has them) and
    #cmd("RECV") ended with 0.],
  [#cmd("APPLY")], [#cmd("APPLY"), only after a clean check: if the same
    steps and #cmd("APPLYCHK") ended with 0.],
  [#cmd("CLEANUP")], [only with #cmd("accept_fmid = false"): IDCAMS deletes
    the staging library, if the same steps, #cmd("APPLYCHK") and the
    #cmd("APPLY") ended with 0 (with 4 for the #cmd("APPLYCHK") and the
    #cmd("APPLY") of a package with a library of #cmd("SRC") elements, and
    for the #cmd("APPLY") of a package with a module in a system library).],
)

JCL does not test a #cmd("COND") against a step that did not run. So each
SMP step names every SMP step before it, not only the one before, and also
the steps that can bypass the #cmd("RECV") (the last #cmd("RECV")#var("n"),
with a module shipped as source also #cmd("GENER1") and #cmd("ASSEM")):
behind a #cmd("RECV") that ended with 8, the #cmd("APPLYCHK") is bypassed,
and an #cmd("APPLY") that named only the #cmd("APPLYCHK") would run without
the check; behind an #cmd("ASSEM") that ended with 8, the #cmd("RECV") is
bypassed, and an #cmd("APPLYCHK") that named only the #cmd("RECV") would go
on to apply a SYSMOD that an earlier run had received. The earlier
#cmd("RECV")#var("n") are not named (JCL takes eight tests on a
#cmd("COND") at most): #cmd("DELOLD") scratches every staging library first,
so after a failed #cmd("RECEIVE") the #cmd("APPLYCHK") has no data set to
allocate under that library's DD, and the job ends there.

With #cmd("accept_fmid") (the default) the job has no #cmd("ACCEPT") and no
#cmd("CLEANUP"). It ends after the #cmd("APPLY"), and its closing comment
says what to do next. The staging libraries stay, because SMP reads the
elements from them again at the #cmd("ACCEPT"). The comment also holds the
#cmd("DELETE") statements of the staging libraries, as comment cards, for a
site that restores a first installation (@ref-smp-restore) or never accepts
the function.

*Return codes.* A clean run ends with return code 0, also with
#cmd("prereq"). The #cmd("APPLY CHECK") and the #cmd("APPLY") stay strict
with #cmd("prereq"): a prerequisite that is not applied ends them with return
code 12 and #cmd("HMA3590     --- ") followed by the identifier and #cmd("REQ")
(@ref-smp-prereq), and the job ends with 12. With #cmd("delete") the
#cmd("APPLY") ends with 4 (#cmd("HMA2461"), @ref-smp-sysmod), and with a
module in a system library as well (@ref-smp-system).

== The Accept Job <ref-smp-accept>

#idx("SMP", "ACCEPT")
#idx("accept job")
The #cmd("ACCEPT") cannot be undone, so it is not a step of the installation
job but a job of its own, which the user submits after trying the product. The
job needs no editing: the staging libraries have fixed names, the same as in
the installation job.

#table(columns: (1.1in, 1fr),
  [Step], [Action],
  [#cmd("GUARD")], [SMP: #cmd("LIST CDS SYSMOD(")#var("fmid")#cmd(")"). Ends
    with 0 while the SYSMOD is in the target zone, and with 4 when it is not.],
  [#cmd("NOTAPPL")], [IDCAMS, with #cmd("COND=(4,NE,GUARD.HMASMP)"): runs only
    when the #cmd("GUARD") ended with 4, and ends the job with return code 8.],
  [#cmd("ACCEPT")], [#cmd("ACCEPT S(")#var("fmid")#cmd(") DIS(WRITE)"), with
    #cmd("BYPASS(REQ)") if #cmd("prereq") is not empty (@ref-smp-prereq).
    Runs only if the #cmd("GUARD") ended with 0.],
  [#cmd("CLEANUP")], [IDCAMS: deletes the staging library, and those of the
    element libraries, if the #cmd("GUARD") ended with 0 and the
    #cmd("ACCEPT") ended with 0. With #cmd("prereq"), or with a module in a
    system library (@ref-smp-system), the #cmd("ACCEPT") ends with 4 by
    design, and the step runs at 4 as well, but not above.],
)

*The guard.* The #cmd("APPLY") enters the SYSMOD in the target zone (CDS) and
a #cmd("RESTORE") takes it out again, so #cmd("LIST CDS") ends with 0 exactly
while the SYSMOD is applied. A SYSMOD that was received and never applied has
no entry there, which is the case after an #cmd("APPLY CHECK") that ended with
12, and after an installation job that never ran. Then the job ends with return
code 8 in the step #cmd("NOTAPPL"), the #cmd("ACCEPT") and the #cmd("CLEANUP")
do not run, and nothing is accepted or scratched. A job step whose #cmd("COND")
names only a step that did not run is not held back, so the #cmd("ACCEPT") and
the #cmd("CLEANUP") name the #cmd("GUARD") themselves.

The guard tests for the entry, not for the status text. A #cmd("RESTORE") that
fails for lack of the DD cards of the #cmd("APPLY") leaves the entry, with the
status #cmd("REC APP RES ERR"), and #cmd("LIST CDS") still ends with 0: the
job goes on. It goes on as well after a #cmd("RESTORE") that SMP refused
(@ref-smp-restore). After a #cmd("RESTORE") that ended with return code 0 the
entry is gone and the job stops at the guard.

A clean run ends with return code 0, or with 4 when #cmd("prereq") is set. A
failed #cmd("ACCEPT") (return code 8 or above, for example a staging library that
was deleted) leaves the staging libraries alone, and the job can be
submitted again once the cause is fixed.

With #cmd("accept_fmid = false") there is no accept job: the level is never
accepted, and the #cmd("CLEANUP") step stays in the installation job, behind
the #cmd("APPLY").

== RESTORE <ref-smp-restore>

#idx("SMP", "RESTORE")#idx("RESTORE")#idx("HMA2452")#idx("HMA3703")
Before the #cmd("ACCEPT"), what #cmd("RESTORE S(")#var("fmid")#cmd(")") does
depends on whether the #cmd("APPLY") deleted a level named in
#cmd("delete"). The statement runs with the DD cards of the #cmd("APPLY").

#table(columns: (1.5in, 1fr),
  [The #cmd("APPLY")], [#cmd("RESTORE")],
  [deleted no SYSMOD: a first installation], [ends with return code 0. The
    modules are deleted from the target library, and the received SYSMOD is
    removed as well.],
  [replaced an earlier level, accepted or not], [is refused: return code 12
    with #cmd("HMA2452") (the SYSMOD selected for restore deletes SYSMODs)
    and #cmd("HMA3703"). Nothing changes, the function stays
    #cmd("REC APP").],
)

After an upgrade the way back is a copy of the product's libraries and of the
SMP data sets, taken together before the installation job. Putting such a copy
back has not been tried. Both cases were measured on a scratch MVS/CE system
with load modules\; a #cmd("RESTORE") of an element library or of a module in
a system library was not measured.

== A Prerequisite That Cannot Be Accepted <ref-smp-prereq>

#idx("SMP", "prereq")
#idx("BYPASS(REQ)")
With #cmd("[smp] prereq"), the SYSMOD carries the identifiers in
#cmd("++VER(...) REQ(...)"), and the #cmd("APPLY CHECK") and the
#cmd("APPLY") refuse to go on while one of them is not applied: they end with
return code 12 and #cmd("HMA3590     --- ") followed by the identifier and
#cmd("REQ"). SMP checks a requisite against the target zone at #cmd("APPLY")
and against the distribution zone at #cmd("ACCEPT"). A prerequisite that is
applied but cannot be accepted, such as a usermod whose own requisite is not
accepted either, would let the #cmd("ACCEPT") end with 12 on every system.

So when #cmd("prereq") is not empty, the ACCEPT of the accept job is

```
 ACCEPT S(TABC120) BYPASS(REQ) DIS(WRITE) .
```

for the product's own SYSMOD alone, and the header of the job says why. One
#cmd("BYPASS(REQ)") covers every identifier of the list. The
#cmd("APPLY CHECK") and the #cmd("APPLY") of the installation job stay
strict, and the requisite is still written as #cmd("REQ"). The accept job
ends with return code 4 and #cmd("HMA3590     --- ") #var("id")
#cmd(" REQ BYPASSED") for each prerequisite: that is expected. Without
#cmd("prereq"), the step has no #cmd("BYPASS").

The installation job does not submit the accept job. The accept job checks
what the installation job did (the guard, @ref-smp-accept): after an
#cmd("APPLY CHECK") that failed on a missing prerequisite the SYSMOD is
received and not applied, so the job ends in #cmd("NOTAPPL") and does not take
the #cmd("ACCEPT") with the requisite bypassed. Submit it after an
installation job whose #cmd("APPLY CHECK") and #cmd("APPLY") ended with return
code 0, or with 4 for #cmd("HMA2461") (a predecessor in #cmd("delete"), the
normal end of an upgrade), #cmd("HMA4441") (a library of #cmd("SRC")
elements) or #cmd("HMA2391") with #cmd("RETURN CODE=08") (a module in a
system library, @ref-smp-system) alone, and not after 8 or 12, as the header of the job says. The
guard looks for the SYSMOD in the target zone, not at the return code of the
installation job.

== The SYSMOD <ref-smp-sysmod>

For a release 1.2.0 of a product with two modules, one with aliases,
that requires #cmd("TXYZ100") and replaces #cmd("TABC110"):

```
++FUNCTION(TABC120) .
++VER(Z038) REQ(TXYZ100) DELETE(TABC110)
   /* prod 1.2.0                                                 */
   /* Load modules are copied from the LKLIB, not re-bound.      */ .
++JCLIN .
//TABC120 JOB 1,'PROD JCLIN',MSGLEVEL=1,CLASS=A
//COPYLOAD EXEC PGM=IEBCOPY
//AABCLOD  DD  DISP=SHR,DSN=ABC.AABCLOD
//LINKLIB  DD  DISP=SHR,DSN=ABC.LINKLIB
//SYSIN    DD  *
  COPY INDD=AABCLOD,OUTDD=LINKLIB
  SELECT MEMBER=(...)
/*
++MOD(ABCSRV) LKLIB(LKLIB) DISTLIB(AABCLOD)
      TALIAS(ABC,ABCX) .
++MOD(ABCUTIL1) LKLIB(LKLIB) DISTLIB(AABCLOD) .
```

#cmd("REQ") and #cmd("DELETE") appear only when #cmd("prereq") and
#cmd("delete") are not empty, the identifiers separated by commas. A
#cmd("++VER") that would reach beyond column 71 continues on further cards:

```
++VER(Z038) DELETE(TABC116,TABC115,TABC114,TABC113,TABC112,TABC111,
                   TABC110)
```

The first comment card names the product and the version. #cmd("LKLIB"),
#cmd("DISTLIB"), #cmd("INDD") and #cmd("OUTDD") are the DD names of the data
sets (@ref-smp-ddnames). The modules follow in name order. A
#cmd("TALIAS") card that would reach beyond column 71 is an error.

The #cmd("++JCLIN") is a copy, so SMP copies each module as it was linked
and keeps its attributes, entry point and authorization code. Aliases
travel as #cmd("TALIAS").

== A Module in a System Library <ref-smp-system>

#idx("system library")
#idx("LPALIB")
#idx("IFOX00")
A module with #cmd("[module.")#var("NAME")#cmd(".smp]") (@ref-toml-module-smp)
is not copied into the product's target. The JCLIN link-edits it into the
system library, and it travels as its assembler source. For
#cmd("syslib = \"LPALIB\""), #cmd("distlib = \"AOST4\""), the SYSMOD of
@ref-smp-sysmod gets a third comment card, a step of its own in the JCLIN
behind the #cmd("COPYLOAD"), and the module's #cmd("++MOD") as its last
statement:

```
   /* Load modules are copied from the LKLIB, not re-bound.      */
   /* IGX00011 is assembled at install, linked into LPALIB.      */ .
++JCLIN .
...
//IGX00011 EXEC PGM=IEWL,PARM='MAP,LIST,NCAL,RENT,REUS,REFR'
//AOST4    DD  DISP=SHR,DSN=SYS1.AOST4
//SYSLMOD  DD  DISP=SHR,DSN=SYS1.LPALIB
//SYSLIN   DD  *
  INCLUDE AOST4(IGX00011)
  NAME IGX00011(R)
/*
++MOD(ABCSRV) LKLIB(LKLIB) DISTLIB(AABCLOD) .
++MOD(IGX00011) DISTLIB(AOST4) .
```

The module is in neither the load TRANSMIT file nor the #cmd("COPYLOAD").
The installation job carries its source, and before the #cmd("RECEIVE") it
writes the SYSMOD to #cmd("&&MCS") (#cmd("GENER1")) and assembles the source
with IFOX00 against the system's own #cmd("SYS1.MACLIB") and
#cmd("SYS1.AMODGEN") (#cmd("ASSEM")). The object deck lands behind the last
card of the SYSMOD, the module's #cmd("++MOD"), and SMP receives a plain
object deck. The #cmd("PARM") of the link-edit gives SMP the attributes of the
module: SMP links it with them and records them for the load module
(#cmd("LIST CDS LMOD"), #cmd("LKED ATTRIBUTES")). The source has at most 80
columns, plain ASCII, no tabs and no line beginning with #cmd("@@"); the
job's own cards are still held to column 71.

*The DD cards.* #cmd("SYS1.AOST4") is a DD of the SMPAPP procedure of
MVS/CE but not of TK5, and the #cmd("ACCEPT") writes the module there. The
#cmd("APPLY CHECK"), #cmd("APPLY") and #cmd("ACCEPT") steps therefore carry
a card #cmd("//HMASMP.AOST4") ahead of the product's own: an override on
MVS/CE, an addition on TK5, the same text on both. A library every
procedure has (#cmd("LPALIB")) gets no card. With #cmd("procedure") set, the
card is written only where that procedure lacks the library. When the
product's own libraries override procedure DDs as well, the order differs
between the systems, and #cmd("mbt package") asks for #cmd("procedure").

*Return codes.* The #cmd("APPLY") link-edits the module with an
#cmd("INCLUDE") of the module from the system library, where it is not: new,
or taken out by the #cmd("DELETE") of the level before. The link edit ends
with 8 on #cmd("IEW0342"), SMP reports #cmd("HMA2391") #cmd("LINK
SUCCESSFUL") with #cmd("RETURN CODE=08"), and the #cmd("APPLY") ends with 4.
The #cmd("ACCEPT") ends with 4 for the same reason, with #cmd("HMA2471 BLDL
FAILED IN LIBRARY AOST4") before #cmd("HMA2390 LINK SUCCESSFUL"). Both are
the normal end, and the #cmd("CLEANUP") steps run at 4. The #cmd("APPLY
CHECK") ends with 0.

*The upgrade.* A #cmd("DELETE") takes the module of the level before out of
the library its LMOD entry names. Measured on TK5, with the module shipped
before through #cmd("COPYLOAD") into the product's target: the
#cmd("APPLY") deleted it there (#cmd("HMA2240") on the target's DD) and
linked the new one into #cmd("SYS1.LPALIB"), the #cmd("ACCEPT") deleted it
from the product's distribution library and linked it into
#cmd("SYS1.AOST4"). From one level in #cmd("LPALIB") to the next, the
#cmd("APPLY") deletes it from #cmd("LPALIB") and links it again, the
#cmd("ACCEPT") does the same in #cmd("AOST4"). Both zones then record the new
level as the module's #cmd("FMID") and #cmd("RMID") with
#cmd("DISTLIB=AOST4"), and the load module with #cmd("SYSTEM LIBRARY =
LPALIB").

#idx("REFR")
#idx("refreshable")
*A copy SMP did not put there.* The #cmd("INCLUDE") of the module from the
system library finds a member if one is there, and the #cmd("APPLY") takes it
into the link. Measured on TK5, with a package with the attributes of the
example above (#cmd("syslib"), #cmd("distlib"), #cmd("PARM")
#cmd("RENT,REUS,REFR")) installed over a system where an
earlier release had copied the module into #cmd("SYS1.LPALIB") by hand, not
refreshable:

- The #cmd("APPLY") link-edit has #cmd("INCLUDE SMPWRK3(IGX00011)"), then
  #cmd("INCLUDE LPALIB(IGX00011)"). SMP reports #cmd("HMA2390") with
  #cmd("RETURN CODE=00"), not #cmd("HMA2391") with 8, and the listing says
  #cmd("MODULE HAS BEEN MARKED REENTERABLE, REUSABLE, AND NOT REFRESHABLE").
  #cmd("IEHLIST") shows the attribute bytes #cmd("C3F2") for the member in
  #cmd("LPALIB").
- The #cmd("ACCEPT") link-edit includes only the new object. The member in
  #cmd("AOST4") is refreshable (#cmd("C373")).
- The #cmd("ACDS") (the distribution zone) still records
  #cmd("LKED ATTRIBUTES = RENT REUS REFR DC"). The text of the module is
  byte-identical in all three copies.

The link takes the attributes from the old member, not from the #cmd("PARM"),
and the #cmd("ACDS") records the #cmd("PARM"), so it does not show the
difference. A first installation, where there is nothing to include, is not
affected. The user takes the foreign copy out of the library before the first
#cmd("APPLY") (not measured as a sequence\; derived from the first
installation) and reads the attributes of the result from #cmd("IEHLIST") or
from the listing of the link edit. Not measured: what the missing
#cmd("REFR") means for the LPA at an IPL with #cmd("CLPA"), what the #cmd("CDS")
records, and a foreign copy that is refreshable.

A module in #cmd("SYS1.LPALIB") or #cmd("SYS1.SVCLIB") takes effect at the
next IPL with #cmd("CLPA"), one in #cmd("SYS1.LINKLIB") at the next IPL. The
installation job says so in its header\; the IPL is the operator's. Measured
is #cmd("LPALIB") with #cmd("AOST4"), on TK5 and MVS/CE\; #cmd("LINKLIB")
and #cmd("SVCLIB") are accepted by the same rules and not measured.

== Libraries as SMP Elements <ref-smp-elements>

A library with #cmd("element = \"MAC\"") or #cmd("\"SRC\"")
(@ref-toml-distlib) is installed by SMP, member by member, not received
into its target as a plain data set. Every member becomes an element of the
SYSMOD, after the #cmd("++VER") and before the #cmd("++JCLIN"):

```
++MAC(DAYSBETW) DISTLIB(ARXLIB) SYSLIB(RXLIB) TXLIB(DAYSBETW) .
++SRC(XMAS) DISTLIB(ASAMPLES) SYSLIB(SAMPLES) TXLIB(XMAS) .
```

#cmd("DISTLIB") and #cmd("SYSLIB") are the DD names of the distribution and
the target library, #cmd("TXLIB") the DD name of the card that points to the
member. The members are in name order, the libraries in the order of the
configuration in a `project.toml` and sorted by `dir` in an `mbt.toml`.

*The staging library and the TXLIB cards.* The library travels as a TRANSMIT
file of its own and is received into the staging library, by default
#var("NAME")#cmd(".T")#var("DIR"). The installation job and the accept job
have one DD card per element, in the #cmd("RECEIVE"), #cmd("APPLY CHECK"),
#cmd("APPLY") and #cmd("ACCEPT") steps, each pointing to the member of the same name:

```
//DAYSBETW DD  DISP=SHR,DSN=ABC.TRXLIB(DAYSBETW)
```

SMP reads the element again in each of the four steps (the last one is the
#cmd("ACCEPT") of the accept job) and fails with
#cmd("HMA2832") (DDCARD MISSING) when the card is not there. The DD name is
the member name, except when that name is taken: a name of the SMP
procedures or beginning with #cmd("SMP") or #cmd("SYS"), the DD name of
one of the libraries of the job, or a name already used by the other type.
Those members get #cmd("TX000001"), #cmd("TX000002"), and so on. A card
that would pass column 71 continues on a second card. The target and
distribution libraries are DDs of the #cmd("APPLY") and #cmd("ACCEPT")
steps and are allocated by the allocation job, like the load libraries.

A library of 116 members and one of 122 make about 240 DD cards in each of
the four steps. They fit: the TIOT limit was not reached on MVS/CE nor on
TK5 with 235 cards in a step at the job card's #cmd("REGION=4096K").

*What a member must be.* Fixed 80, no other format. All 80 columns reach the
library unchanged, columns 73 to 80 included. #cmd("mbt package") checks
every file before it makes the TRANSMIT file and stops, naming file, line
and column, for a line past column 80 (tabs are expanded to every eighth
column and trailing blanks do not count), a control character, and a
character CP037 has no equivalent for. A file that is valid UTF-8 is
read as UTF-8 and a character up to #cmd("U+00FF") is passed on as Latin-1,
which #cmd("xmit370") converts through CP037\; any other
file is read as Latin-1, as #cmd("xmit370") reads it. Nothing is
renumbered, cut or stripped.

*Return codes.* With a library of #cmd("SRC") elements the #cmd("APPLY
CHECK") and the #cmd("APPLY") end at return code 4 (#cmd("HMA4441"), twice
per element: SMP has no assembly step for the source and says so), so the
job allows 4 there and goes on. The guard of the accept job lists the SYSMOD
and ends at 0, so the accept job ends at 0 as well.
The installation job's header says so. A project without such a library
keeps the check on 0.

*A name SMP already knows.* An element name belongs to one SYSMOD. A
#cmd("MAC") whose name is in the target system's CDS already, delivered by
another SYSMOD, is not installed: the element shows as #cmd("NOT SEL") in the
#cmd("APPLY") and the return code stays 0. Nothing is wrong with the member
in the library\; the system's own element stays. A #cmd("SRC") is worse when
its name is that of a load module (#cmd("MOD")) in the CDS: SMP takes the
member for the source of that module and assembles it. When the assembly
fails (it did on MVS/CE for a REXX member named like a TSO command) the
#cmd("APPLY") ends at return code 12 with #cmd("HMA2402") and
#cmd("HMA3020") and the SYSMOD is not applied. If the assembly worked, the
module would be replaced.

#cmd("mbt package") therefore prints the names of every element library,
with the statements to run on the target system before the first
installation (a #cmd("LIST") statement takes one element type, so a
library of sources has two):

```
120 SRC elements for ABC.SAMPLES (library samples) -- ...:
    LIST CDS MOD(ALPHA,BETA,...) .
    LIST CDS SRC(ALPHA,BETA,...) .
```

A name listed under #cmd("MODULE ENTRIES") or under another SYSMOD's
entries is a collision\: rename the member's file.

*Dropping a member.* The next minor release names its predecessor in
#cmd("delete"). SMP deletes every element of the predecessor from the target
and distribution libraries, and installs those the new SYSMOD has. A member
the later version no longer has is gone from both libraries
afterwards (measured with 114 and 121 members: the dropped ones were absent
from the target library and the distribution library, a new one was
present, a changed one had its new content). The #cmd("APPLY") ends at 4
with #cmd("HMA2461") and the #cmd("ACCEPT") at 0, as for a library of load
modules only (@ref-smp-sysmod).

*Staging libraries.* The #cmd("CLEANUP") step of the accept job deletes the
staging library of every element library together with that of the load
modules, once the #cmd("ACCEPT") has ended, since SMP has copied what it needs.
Until then they stay, because SMP reads the elements from them again at the
#cmd("ACCEPT"). The closing comment of the installation job lists the
#cmd("DELETE") statements for all of them.

== Prerelease Builds <ref-smp-prerelease>

#idx("prerelease", "SMP package")#idx("FMID", "throwaway")
A version with #cmd("-dev") or #cmd("-rc")#var("n") gets no derived FMID.
The FMID derived from #cmd("1.4.0-dev") is the one of the release 1.4.0, and
an installation spends an identifier for good (_MBT User's Guide_, "The Function Identifier"). An
installation of the prerelease build would therefore:

- *spend the release's identifier*, so that the release itself can no longer
  be installed under it on that system\;
- *take the modules*: SMP gives a module to the SYSMOD that owns its name, so
  a later patch release of the previous minor, shipped under an identifier of
  its own, installs nothing. Its elements are #cmd("NOT SEL"), and every step
  still ends with return code 0 (_MBT User's Guide_, "Checking an Installation").

#cmd("mbt package") and #cmd("mbt dist") refuse such a version, with return
code 2, unless #cmd("[smp] fmid") is set:

```
[mbt] ERROR: version 1.0.0-dev is a prerelease: the derived FMID TSUM100 is the release's, and an install of this build would spend it and block the release and patch releases of the previous minor (NOT SEL) -- set [smp] fmid and delete explicitly, to a throwaway id (Reference, SMP chapter)
```

#cmd("mbt package") builds and writes the load TRANSMIT file and the library
archive before it refuses\; the installation package is not written. A
project without #cmd("[distribution]") is not affected.

*A throwaway installation.* To get an installable package from a
prerelease, set both keys:

```toml
[smp]
fmid   = "TTST100"
delete = []
```

#deflist(width: 1.2in,
  [*The identifier*], [seven characters, a letter and six letters or
    digits\; MBT checks nothing more. It is not checked against the
    derived one either: #cmd("TSUM100") for #cmd("1.0.0-dev") is accepted and
    has all the consequences above. Take one that no release will carry,
    for example under a prefix that no product uses. Once installed anywhere,
    it is spent like any other.],
  [*delete*], [is required with an explicit #cmd("fmid"). #cmd("[]") means
    the build replaces nothing, which is right on a system where the product
    is not installed. A throwaway SYSMOD that replaces nothing does not own
    the modules the product already has: on a system that carries the
    product, its elements come back #cmd("NOT SEL") with return code 0. Give
    the modules of the throwaway build names the product does not use, or
    install on a system without the product. Naming the product's
    identifier in #cmd("delete") instead deletes the installed level's
    modules.],
  [*Checking*], [the target library's member list shows whether anything
    was installed, not the return codes (_MBT User's Guide_, "Checking an Installation").],
)

MBT does not notice a throwaway identifier at a release. The version
#cmd("1.4.0") with an explicit #cmd("fmid") is packaged under that
#cmd("fmid"), without a warning. Remove #cmd("fmid") from #cmd("[smp]")
again, put #cmd("prefix") back, and set #cmd("delete") as
@ref-smp-replace describes, before #cmd("mbt release")
(_MBT User's Guide_, "Releasing").

#cmd("mbt prerelease") tags the commit and does not package\; the release
workflow does, on the tag (_MBT User's Guide_, "The Workflows"). For a product with
#cmd("[distribution]") and a derived FMID, the #cmd("Package") step of
#cmd("release3.yml") fails with the message above and nothing is published,
until the project sets a throwaway #cmd("fmid") and #cmd("delete").


== Replacing a Throwaway Installation <ref-smp-replace>

#idx("FMID", "throwaway, replacing")#idx("DELETE", "throwaway")
The release replaces a throwaway installation the way it replaces its
predecessor: it names the throwaway identifier in #cmd("delete"). MBT derives
only the identifier of the previous minor. A #cmd("delete") that is set takes
the place of the derived one, it does not add to it. After a throwaway
#cmd("TTST1D0") was installed, the release 1.1.0 therefore names both:

```toml
[smp]
prefix = "TSUM"
delete = ["TSUM100", "TTST1D0"]
```

For a release #var("x")#cmd(".0.0") there is no derived #cmd("delete") at all\;
set it to the throwaway identifier next to whatever the release replaces,
or to #cmd("[]") for a first level that no throwaway build was installed
for. Take #cmd("fmid") out and put #cmd("prefix") back, as above.

The following was observed on a scratch MVS/CE system with SMP4, with small
C modules that SMP copies from a #cmd("++JCLIN"), as MBT writes them
(@ref-smp-sysmod). It was not observed on TK5, nor with other element types
such as macros, source or modules shared by several load modules.

#deflist(width: 1.4in,
  [*The throwaway is named*], [The release is received, applied and
    accepted. It becomes the owner of the modules in the target zone and in
    the distribution zone. #cmd("LIST") shows the throwaway identifier and
    the previous minor as deleted, with #cmd("DELBY") naming the release.
    The target and the distribution library hold exactly the modules of the
    release, and the modules report the release's version when they run.
    The #cmd("APPLY") ends with return code 4 and #cmd("HMA2461") for every
    identifier in #cmd("delete") that is installed, as in an upgrade
    (_MBT User's Guide_, "Upgrading an Installation").],
  [*The throwaway has modules of its own names*], [They are deleted from both
    libraries, with #cmd("HMA2240") for each, and the release installs its
    own. A throwaway build whose modules carry names the product does not
    use leaves nothing behind once it is named in #cmd("delete").],
  [*The throwaway was never installed*], [Naming it costs nothing. SMP
    gives no message and no return code for it. It does record the
    identifier as deleted by the release, in both zones, so it is spent.
    List every throwaway identifier that may be installed on any system the
    release goes to.],
  [*Several throwaway levels*], [A second throwaway build can name the first in
    its own #cmd("delete"), and the release can name the whole chain. The
    release then owns the modules, all identifiers are recorded as deleted,
    and the libraries hold only the release's modules. Installing the same
    throwaway identifier again, while it is installed, ends with return
    code 0.],
)

*The throwaway is not named.* Two things can happen. Neither is an error for
SMP:

- *The release has the module names of the throwaway build.* #cmd("RECEIVE"),
  #cmd("APPLY") and #cmd("ACCEPT") all end with return code 0, and no
  #cmd("HMA2380") message appears for any module. The elements of the
  release come back #cmd("NOT SEL") against the release's own SYSMOD. The
  release is recorded as applied and accepted, but it owns no module. The
  throwaway build stays the owner, and it is what runs.
- *The release has other module names.* It installs, and the throwaway build
  stays installed beside it, with its modules and its identifier not
  deleted.

#note[In the element summary of a correct upgrade, a module the release
applied also shows a line #cmd("NOT SEL") that ends in #cmd("DELETED"): that
is the deleted SYSMOD, which SMP does not select, and it is normal. The
failure is a module that is #cmd("NOT SEL") against the *new* SYSMOD, with no
#cmd("HMA2380").]

*Checking.* Do not rely on the return code to tell these cases from a
replacement. What does (_MBT User's Guide_, "Checking an Installation"):

+ #cmd("HMA2380 COPY SUCCESSFUL") for each module and each library, with the
  release's identifier as #cmd("SYSMOD"), in the #cmd("APPLY") and in the
  #cmd("ACCEPT")\;
+ #cmd("LIST") of the release and of the throwaway identifier in both zones:
  the release applied and accepted, the other with #cmd("DELBY") naming the
  release\;
+ #cmd("LIST") of the modules, with the release as the last updater\;
+ the member lists of the target and the distribution library.

*A library of its own.* A #cmd("DELETE") acts on the library that the DD name
of the deleting job resolves to. A throwaway installed into a target library
of its own, set with #cmd("[smp] target"), is not cleaned by the release,
whose job points at the product's library. Its modules stay and run from that
library, and a library that comes earlier in the STEPLIB than the product's
hides the release's modules. Take such a library out of the STEPLIB, or delete
it, after the release is installed. For the same reason a throwaway build
that names the product's identifier in #cmd("delete") deletes the modules of
the installed level only in its own target library.

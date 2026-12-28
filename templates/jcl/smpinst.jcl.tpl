$JOBCARD
//*********************************************************************
//* $PRODUCT $VERSION -- SMP4 install, FMID $FMID
//*
//* BEFORE YOU SUBMIT
//*   1. run the allocation job once ever (skip it for an upgrade,
//*      the datasets already exist):
//*        $ALLOC_JOB
//*   2. upload the shipped .xmit files to MVS in BINARY
//*      (RECFM=FB, LRECL=80) -- any dataset names you like
//*   3. replace every $EDIT_PREFIX.* below with the names you used
//*   4. MVS/CE may need a volume on each RECEIVE: take the
//*      comment marks off the VOLUME line there and name the volume
//*      (PUB000 on a stock MVS/CE). On TK5 leave those lines alone.
//*      ------ steps 3 and 4 are the only edits the job needs ------$NO_RESTORE_NOTE
//*
//* WHAT THIS JOB DOES
$RECEIVE_SUMMARY
//*   RECV      receive SYSMOD $FMID into the SMP inventory
//*   APPLYCHK  dry run; APPLY only proceeds if this ends $CHECK_RC
//*   APPLY     $APPLY_WHAT
$ACCEPT_SUMMARY
//*
$SMP_SCOPE
//*
//* SUBMITTED AGAIN
//*   Each SMP step names the steps before it that it depends on (the
//*   last RECEIVE, the assembly where there is one, and the SMP
//*   steps), so none runs behind a failed or skipped one. A SYSMOD
//*   that is already received ends the RECV with RC 08 (HMA3862): no
//*   APPLYCHK, no APPLY, and the job ends RC 08. Take the SYSMOD out
//*   first (REJECT if it is only received, RESTORE if it is applied),
//*   then submit the job again.$RERUN_NOTE
//*
//* The SYSMOD travels inline in this job -- it is plain text, so
//* there is no third file to upload and no dataset to allocate for
//* it. Measured on SMP 4 level 04.48: received RC 0, and the stored
//* PTS member came back byte-identical.
//*********************************************************************
//*
//* ---- unpack the shipped libraries ---------------------------------
$RECEIVE_STEPS
//*
//* ---- RECEIVE the SYSMOD -------------------------------------------
//* DD DATA, not DD *: the SYSMOD carries the JCLIN, whose cards start
//* with // in column 1, and a /* card closing the inline copy
//* statements. Either would cut a DD * stream short. DLM= moves the
//* terminator somewhere the SYSMOD never goes.
//*
$RECEIVE_SYSMOD
//SMPCNTL  DD  *
 RESETRC .
 RECEIVE SELECT($FMID) .
/*$RECV_DDS
//*
//* ---- APPLY CHECK: reports what would happen, changes nothing ------
//* NOTE ON THE DD ORDER: every DD that OVERRIDES one the SMPAPP
//* procedure already has must come before every DD that is ADDED to
//* the step. In the wrong order the override is not an override at
//* all -- both datasets are allocated under the same ddname, SMP
//* quietly uses the procedure's, and the messages still name the
//* ddname you wanted. Do not reorder them.
//*
$APPLYCHK_EXEC
$APPLY_DDS
//SMPCNTL  DD  *
 APPLY S($FMID) CHECK .
/*
//*
//* ---- APPLY --------------------------------------------------------
$APPLY_EXEC
$APPLY_DDS
//SMPCNTL  DD  *
 APPLY S($FMID) DIS(WRITE) .
/*
$ACCEPT_STEP
$CLEANUP_STEP

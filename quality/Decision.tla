-------------------------- MODULE Decision ------------------------
\* SPDX-License-Identifier: Apache-2.0
\* One team/work/opening/decision, a named lead, arbitrary dispatchers serialized
\* by goal row lock. Commit is the issue. Read is another locked validation.
EXTENDS Naturals
CONSTANT Fault
VARIABLES gate, missing, phase, issued, crashed, replayed, deferred, bad
Keys == {"lead","policy","assigned","current","scope","pending","proof"}
Init == /\ gate={} /\ missing=FALSE /\ phase="pending" /\ issued=0
        /\ crashed=FALSE /\ replayed=FALSE /\ deferred=FALSE /\ bad=FALSE
Withdraw == /\ \E x \in Keys \ gate: gate'=gate \cup {x}
            /\ UNCHANGED <<missing,phase,issued,crashed,replayed,deferred,bad>>
Outage == /\ ~missing /\ missing'=TRUE
          /\ UNCHANGED <<gate,phase,issued,crashed,replayed,deferred,bad>>
Repair == /\ missing /\ missing'=FALSE
          /\ UNCHANGED <<gate,phase,issued,crashed,replayed,deferred,bad>>
Live == (gate={} /\ ~missing)
Dispatch == /\ phase#"suppressed"
            /\ LET allowed == (gate={} \/ gate={Fault}) /\ ~missing
                   terminal == ("assigned" \in gate \/ (gate={"current"} /\ ~missing))
                   dropped == (Fault="lost" /\ missing /\ gate={})
               IN /\ phase'=IF allowed THEN "issued"
                              ELSE IF terminal \/ dropped THEN "suppressed" ELSE "deferred"
                  /\ issued'=IF allowed /\ (issued=0 \/ Fault="duplicate") THEN issued+1 ELSE issued
                  /\ deferred'=(deferred \/ (missing /\ gate={} /\ phase'="deferred" /\ issued=0))
                  /\ bad'=(bad \/ (allowed /\ ~Live) \/ dropped)
            /\ replayed'=(replayed \/ (crashed /\ phase'="issued"))
            /\ UNCHANGED <<gate,missing,crashed>>
Crash == /\ issued=1 /\ ~crashed /\ crashed'=TRUE
         /\ UNCHANGED <<gate,missing,phase,issued,replayed,deferred,bad>>
Read == /\ phase="issued"
        /\ bad'=(bad \/ (~Live /\ Fault="cached"))
        /\ UNCHANGED <<gate,missing,phase,issued,crashed,replayed,deferred>>
Next == Withdraw \/ Outage \/ Repair \/ Dispatch \/ Crash \/ Read
Safety == issued<=1 /\ ~bad /\ (phase="issued" => issued=1)
NoRecovery == ~(Live /\ deferred /\ replayed /\ issued=1)
===================================================================

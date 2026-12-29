--------------------------- MODULE Goal ------------------------------
\* SPDX-License-Identifier: Apache-2.0
\* One stream: hit 1, quiet 2, hit 3. A wake rereads the authoritative head.
\* Atomic reserve and publish. Lost notifications and arbitrary retries may
\* skip intermediate heads. Independent withdrawals can occur between transaction boundaries.
EXTENDS Naturals, FiniteSets
CONSTANT Fault
VARIABLES head, cursor, gate, pending, budget, last, raised, stable, elapsed,
          gen, emitted, crashed, bad
Keys == {"owner","policy","restore","cancel","steer","age","team"}
Init == /\ head=1 /\ cursor=0 /\ gate={} /\ pending=0 /\ budget=0
        /\ last=0 /\ raised=FALSE /\ stable=FALSE /\ elapsed=FALSE /\ gen=1
        /\ emitted={} /\ crashed=FALSE /\ bad=FALSE
Advance == /\ head < 3 /\ head' = head+1
           /\ UNCHANGED <<cursor,gate,pending,budget,last,raised,stable,elapsed,
                            gen,emitted,crashed,bad>>
Withdraw == /\ \E x \in Keys \ gate: gate' = gate \cup {x}
            /\ UNCHANGED <<head,cursor,pending,budget,last,raised,stable,elapsed,
                              gen,emitted,crashed,bad>>
Claim == /\ pending=0 /\ gate={}
         /\ budget < (IF Fault="budget" THEN 6 ELSE 5)
         /\ (head>cursor \/ last=2 \/ Fault="duplicate")
         /\ pending'=head /\ budget'=budget+1
         /\ UNCHANGED <<head,cursor,gate,last,raised,stable,elapsed,gen,emitted,crashed,bad>>
Crash == /\ pending>0 /\ ~crashed /\ crashed'=TRUE /\ pending'=0
         /\ UNCHANGED <<head,cursor,gate,budget,last,raised,stable,elapsed,gen,emitted,bad>>
Wait == /\ last=2 /\ ~elapsed /\ elapsed'=TRUE
        /\ UNCHANGED <<head,cursor,gate,pending,budget,last,raised,stable,gen,emitted,crashed,bad>>
Publish == /\ pending>0 /\ (pending=head \/ Fault="head")
           /\ (gate={} \/ gate={Fault})
           /\ LET quiet == pending=2
                  rearm == quiet /\ raised /\ last=2 /\ (elapsed \/ Fault="flap")
                  post == ~quiet /\ (~raised \/ Fault="duplicate")
              IN /\ raised' = IF quiet THEN raised /\ ~rearm ELSE TRUE
                 /\ gen' = IF rearm THEN gen+1 ELSE gen
                 /\ emitted'= IF post THEN emitted \cup {gen} ELSE emitted
                 /\ last'= IF quiet /\ raised /\ ~rearm THEN 2 ELSE 0
                 /\ elapsed' = (last'=2 /\ elapsed)
                 /\ stable'=(stable \/ (rearm /\ elapsed))
                 /\ bad'=(bad \/ (post /\ (gate#{} \/ pending#head \/ gen \in emitted))
                         \/ (rearm /\ ~elapsed))
           /\ pending'=0 /\ cursor'=pending
           /\ UNCHANGED <<head,gate,budget,crashed>>
Next == Advance \/ Claim \/ Crash \/ Wait \/ Withdraw \/ Publish
Safety == ~bad /\ budget<=5 /\ cursor<=head /\ (gen=1 \/ stable) /\ Cardinality(emitted)<=2
NoRecovery == ~(crashed /\ emitted={1,2} /\ gate={} /\ cursor=3)
=====================================================================

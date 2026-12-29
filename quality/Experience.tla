--------------------------- MODULE Experience ------------------------
\* SPDX-License-Identifier: Apache-2.0
\* A dereference is the linearization point inside the current scoped transaction.
EXTENDS Naturals
CONSTANT Fault
VARIABLES head, held, blocked, cold, seen, unsafe, recovered
Keys == {"team","author","reader","policy","schema","time","withdraw","digest"}
Init == /\ recovered=FALSE /\ head=1 /\ held=0 /\ blocked={} /\ cold=FALSE /\ seen=FALSE /\ unsafe=FALSE
Discover == /\ held#head /\ held'=head
            /\ UNCHANGED <<recovered,head,blocked,cold,seen,unsafe>>
Advance == /\ head=1 /\ head'=2
           /\ UNCHANGED <<recovered,held,blocked,cold,seen,unsafe>>
Block == /\ \E k \in Keys \ blocked : blocked'=blocked \cup {k}
         /\ UNCHANGED <<recovered,held,head,cold,seen,unsafe>>
Restore == /\ ~cold /\ cold'=TRUE /\ seen'=FALSE
           /\ UNCHANGED <<recovered,head,held,blocked,unsafe>>
Resume == /\ cold /\ cold'=FALSE
          /\ held'=0 /\ recovered'=TRUE
          /\ UNCHANGED <<head,blocked,seen,unsafe>>
Use == /\ held>0 /\ (held=head \/ Fault="stale")
       /\ (~cold \/ Fault="restore") /\ (blocked={} \/ blocked={Fault})
       /\ unsafe'=(unsafe \/ cold \/ held#head \/ blocked#{})
       /\ seen'=TRUE
       /\ UNCHANGED <<recovered,held,head,blocked,cold>>
Next == Advance \/ Discover \/ Block \/ Restore \/ Resume \/ Use
Safety == ~unsafe
NoRecovery == ~(recovered /\ seen /\ head=2 /\ held=2)
======================================================================

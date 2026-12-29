--------------------------- MODULE Receipt -------------------------------
\* SPDX-License-Identifier: Apache-2.0
\* One stable work, one immutable admission per candidate. Two CAS competitors.
EXTENDS Naturals, FiniteSets
CONSTANT Fault
Actors == {"lead", "peer", "requester", "foreign"}
Valid == {"lead","peer"}
VARIABLES active, rev, tickets, locked, phase, owner, written, unsafe, recovered, lost
vars == <<active,rev,tickets,locked,phase,owner,written,unsafe,recovered,lost>>
Init == /\ active = Valid
        /\ rev = 1 /\ tickets = [a \in Actors |-> 0]
        /\ locked = "-" /\ phase = "open" /\ owner = "-"
        /\ written = 0 /\ unsafe = FALSE /\ recovered = "-" /\ lost = FALSE

Submit(a) == /\ phase = "open" /\ tickets[a] = 0
             /\ tickets' = [tickets EXCEPT ![a] = rev]
             /\ UNCHANGED <<active,rev,locked,phase,owner,written,unsafe,recovered,lost>>
Revoke(a) == /\ a \in active /\ active' = active \ {a}
             /\ UNCHANGED <<rev,tickets,locked,phase,owner,written,unsafe,recovered,lost>>
NewEvidence == /\ phase = "open" /\ rev = 1 /\ rev' = 2
               /\ UNCHANGED <<active,tickets,locked,phase,owner,written,unsafe,recovered,lost>>
Cancel == /\ phase = "open" /\ phase' = "cancelled"
          /\ UNCHANGED <<active,rev,tickets,locked,owner,written,unsafe,recovered,lost>>
Take(a) == /\ phase = "open" /\ tickets[a] > 0
           /\ (a \in active \/ Fault = "scope")
           /\ (tickets[a] = rev \/ Fault = "version")
           /\ locked' = a /\ phase' = "checking"
           /\ UNCHANGED <<active,rev,tickets,owner,written,unsafe,recovered,lost>>

\* PostgreSQL locks authorization and target through the first insert.
Commit == /\ phase = "checking" /\ (locked \in active \/ Fault \in {"revoke","scope"})
          /\ (tickets[locked] = rev \/ Fault = "version")
          /\ unsafe' = (locked \notin active \/ locked \notin Valid \/ tickets[locked] # rev)
          /\ owner' = locked /\ written' = 1 /\ phase' = "ack"
          /\ UNCHANGED <<active,rev,tickets,locked,recovered,lost>>
Deny == /\ phase = "checking" /\ locked \notin active
        /\ phase' = "open" /\ locked' = "-"
        /\ UNCHANGED <<active,rev,tickets,owner,written,unsafe,recovered,lost>>
Lose == /\ phase = "ack" /\ phase' = "retry" /\ lost' = TRUE
        /\ UNCHANGED <<active,rev,tickets,locked,owner,written,unsafe,recovered>>
Reconcile(a) == /\ phase = "retry" /\ (a = owner \/ Fault = "receipt")
                /\ recovered' = a /\ phase' = "done"
                /\ written' = IF Fault = "double" THEN written+1 ELSE written
                /\ UNCHANGED <<active,rev,tickets,locked,owner,unsafe,lost>>
Project == /\ phase = "ack" /\ phase' = "done"
           /\ UNCHANGED <<active,rev,tickets,locked,owner,written,unsafe,recovered,lost>>
Next == \/ \E a \in Actors : Submit(a) \/ Revoke(a) \/ Take(a) \/ Reconcile(a)
        \/ NewEvidence \/ Cancel \/ Commit \/ Deny \/ Lose \/ Project
Safety == /\ ~unsafe /\ written <= 1
          /\ (written > 0 => owner \in Valid /\ tickets[owner] = rev)
          /\ (recovered # "-" => recovered = owner)
          /\ (phase = "cancelled" => written = 0)
          /\ (phase = "done" => written = 1)
\* A deliberately false invariant witnesses a legal lost-ack retry after revocation.
NoRecovery == ~(phase = "done" /\ lost /\ recovered = "lead" /\ owner \notin active)
=============================================================================

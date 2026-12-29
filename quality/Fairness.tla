--------------------------- MODULE Fairness ----------------------------
\* SPDX-License-Identifier: Apache-2.0
\* A finite cohort already eligible per lane. One command in each lane
\* always loses its lease. First attempts / delayed probes are abstracted
\* to turns. On stable recovery the other two commands can succeed.
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Fault
VARIABLES q, done, up, triedDown, pulse
vars == <<q, done, up, triedDown, pulse>>
Lanes == {"ordinary", "peer", "closing", "peerClosing"}
Healthy == {"first","later"}
Items == Healthy \cup {"stuck"}
Init == /\ q = [i \in Lanes |-> <<"stuck","first","later">>]
        /\ done = [i \in Lanes |-> {}]
        /\ up=FALSE /\ triedDown=FALSE /\ pulse=FALSE

Recover == /\ ~up /\ up'=TRUE
           /\ UNCHANGED <<q, done, triedDown, pulse>>
Turn(i) ==
    /\ Len(q[i]) > 0
    /\ ~(Fault = "starve" /\ i = "peer")
    /\ LET k == Head(q[i])
           rest == Tail(q[i])
           ok == up /\ k \in Healthy
           queue == CASE ok \/ (up /\ Fault = "drop") -> rest
                         [] Fault = "hog" -> q[i]
                         [] OTHER -> Append(rest,k)
       IN /\ q' = [q EXCEPT ![i] = queue]
          /\ done' = [done EXCEPT ![i] = IF ok THEN @ \cup {k} ELSE @]
    /\ triedDown' = (triedDown \/ ~up)
    /\ pulse' = ~pulse
    /\ UNCHANGED up

Next == Recover \/ \E i \in Lanes : Turn(i)
Spec == Init /\ [][Next]_vars /\ WF_vars(Recover) /\ (\A i \in Lanes: WF_vars(Turn(i)))
Safety == \A i \in Lanes :
    LET pending == {q[i][j] : j \in 1..Len(q[i])}
    IN /\ done[i] \subseteq Healthy
       /\ pending \cup done[i] = Items
       /\ pending \cap done[i] = {}
       /\ Cardinality(pending) = Len(q[i])
AllDone == \A i \in Lanes : done[i] = Healthy
Progress == <>AllDone
NoRecovery == ~(up /\ triedDown /\ AllDone)
========================================================================

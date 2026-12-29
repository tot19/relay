----------------------------- MODULE Knowledge -------------------------------
\* SPDX-License-Identifier: Apache-2.0
\* One lookup, two releases, one logical rollback to the first approved cut.
\* Actor, time, evidence and policy facts can be withdrawn before the read.
EXTENDS Naturals
CONSTANT Fault
VARIABLES live, db, cache, valid, phase, restored, effect
vars == <<live,db,cache,valid,phase,restored,effect>>
Checks == {"team","grant","age","policy","viewer","evidence"}
Cut == [v |-> 1, stage |-> "ok"]
Init == /\ phase = "serving" /\ valid = Checks /\ live = Cut /\ db = Cut
        /\ restored = FALSE /\ cache = 0 /\ effect = 0
Discover == /\ phase = "serving" /\ cache = 0 /\ db.stage # "gone"
            /\ cache' = db.v
            /\ UNCHANGED <<live,db,valid,phase,restored,effect>>
Withdraw == /\ phase = "serving" /\ \E x \in valid : valid' = valid \ {x}
            /\ UNCHANGED <<live,db,cache,phase,restored,effect>>
Review == /\ phase = "serving" /\ ~restored /\ live.stage = "draft"
          /\ live' = [live EXCEPT !.stage = "ok"] /\ db' = live'
          /\ UNCHANGED <<cache,phase,valid,restored,effect>>
Propose == /\ phase = "serving" /\ ~restored /\ live = Cut
           /\ live' = [v |-> 2, stage |-> "draft"] /\ db' = live'
           /\ UNCHANGED <<cache,phase,valid,restored,effect>>
Retire == /\ phase = "serving" /\ ~restored /\ live.stage # "gone"
          /\ live' = [live EXCEPT !.stage = "gone"] /\ db' = live'
          /\ UNCHANGED <<cache,phase,valid,restored,effect>>
Restore == /\ phase = "serving" /\ ~restored /\ phase' = "paused"
           /\ restored' = TRUE /\ db' = Cut
           /\ UNCHANGED <<cache,live,valid,effect>>
Resume == /\ phase = "paused" /\ (db = live \/ Fault = "restore")
          /\ phase' = "serving" /\ UNCHANGED <<cache,live,valid,db,restored,effect>>
Use == /\ phase = "serving" /\ cache # 0
       /\ (cache = db.v \/ Fault = "head")
       /\ (db.stage # "gone" \/ Fault = "tombstone")
       /\ (db.stage # "draft" \/ Fault = "review")
       /\ Checks \ valid \subseteq {Fault}
       /\ phase' = "disclosed"
       /\ effect' = IF Fault = "approval" THEN 1 ELSE 0
       /\ UNCHANGED <<live,db,cache,valid,restored>>
Next == Discover \/ Withdraw \/ Review \/ Propose \/ Retire \/ Restore \/ Resume \/ Use
Safety == phase = "disclosed" =>
          (live = db /\ cache = live.v /\ live.stage = "ok" /\ valid = Checks /\ effect = 0)
NoRecovery == ~(phase = "disclosed" /\ restored)
=============================================================================

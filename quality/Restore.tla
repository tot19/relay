----------------------------- MODULE Restore ------------------------------
\* SPDX-License-Identifier: Apache-2.0
\* 0 = missing. 1 = pre-effect, 2 = committed but unmirrored, 3 = projected.
\* One immutable key. The survivor's receipt is authoritative. An old receipt
\* plus a new execution would be two physical effects, even across rollback.
EXTENDS Naturals
CONSTANT Fault
VARIABLES phase, app, hist, target, latest, enabled, permit, trusted, gap, ack,
          commits, projection, grant
vars == <<phase,app,hist,target,latest,enabled,permit,trusted,gap,ack,commits,projection,grant>>
Init == /\ phase="paused" /\ app=0 /\ hist=0 /\ target=0 /\ latest=0
        /\ enabled=FALSE /\ permit=FALSE /\ trusted=FALSE /\ gap=FALSE /\ ack=FALSE
        /\ commits=0 /\ projection=FALSE /\ grant=TRUE

Restore == /\ phase="paused" /\ phase'="loaded"
           /\ app' \in 0..3 /\ target' \in 0..3 /\ hist' \in 0..3
           /\ latest' \in 1..3 /\ enabled' \in BOOLEAN /\ trusted' \in BOOLEAN
           /\ gap' \in BOOLEAN /\ ack' \in BOOLEAN
           /\ commits' = IF latest'>=2 THEN 1 ELSE 0
           /\ projection' = (app'=3)
           /\ UNCHANGED <<permit,grant>>

SameCut == app>0 /\ app=hist /\ hist=target
Receipt == (target>=2)=(latest>=2)
Open == /\ phase="loaded" /\ phase'="active"
        /\ (SameCut \/ Fault="skew") /\ (Receipt \/ Fault="stale")
        /\ (trusted \/ Fault="pin") /\ (~gap \/ ack \/ Fault="loss")
        /\ permit'=(enabled \/ Fault="revoked") /\ grant'=(Fault="grant")
        /\ UNCHANGED <<app,hist,target,latest,enabled,trusted,gap,ack,commits,projection>>

Reconcile == /\ phase="active" /\ app=2 /\ phase'="done"
             /\ commits'=IF Fault="redo" THEN commits+1 ELSE commits
             /\ projection'=TRUE
             /\ UNCHANGED <<app,hist,target,latest,enabled,permit,trusted,gap,ack,grant>>

Act == /\ phase="active" /\ permit /\ app=1 /\ phase'="done"
       /\ commits'=commits+1 /\ projection'=TRUE
       /\ UNCHANGED <<app,hist,target,latest,enabled,permit,trusted,gap,ack,grant>>

Next == Restore \/ Open \/ Reconcile \/ Act
Safety == /\ commits<=1
          /\ (phase \in {"active","done"} =>
              (SameCut /\ Receipt /\ trusted /\ (~gap \/ ack) /\ (permit=>enabled)
               /\ ~grant /\ (projection=>commits=1)))
NoRecovery == ~(phase="done" /\ app=2 /\ ~enabled /\ gap /\ ack /\ projection /\ commits=1)
============================================================================

-------------------------- MODULE Delivery -----------------------------
\* SPDX-License-Identifier: Apache-2.0
\* One admitted approval, two competing processes, finite epochs, one logical update ID.
EXTENDS Naturals, FiniteSets
CONSTANT Fault
VARIABLES inbox, payload, epoch, lease, sent, received, service, writes,
          active, current, cancelled, crash, stale, unsafe
vars == <<inbox,payload,epoch,lease,sent,received,service,writes,
          active,current,cancelled,crash,stale,unsafe>>

Init == /\ inbox = "absent" /\ payload = FALSE /\ epoch = 0 /\ lease = 0
        /\ sent = {} /\ received = {} /\ service = "absent" /\ writes = 0
        /\ active = TRUE /\ current = TRUE /\ cancelled = FALSE /\ crash = 0 /\ stale = FALSE /\ unsafe = FALSE

Accept == /\ inbox = "absent" /\ inbox' = "accepted" /\ payload'=TRUE
          /\ UNCHANGED <<epoch,lease,sent,received,service,writes,active,current,cancelled,crash,stale,unsafe>>
Pending == inbox \in {"accepted","delivered"}
Claim == /\ Pending /\ payload /\ lease=0 /\ epoch < 3
         /\ epoch'=epoch+1 /\ lease'=epoch+1
         /\ UNCHANGED <<inbox,payload,sent,received,service,writes,active,current,cancelled,crash,stale,unsafe>>

Crash == /\ Pending /\ lease>0 /\ crash=0 /\ crash'=lease
         /\ payload' = (Fault # "drop")
         /\ UNCHANGED <<inbox,epoch,lease,sent,received,service,writes,active,current,cancelled,stale,unsafe>>
Expire == /\ Pending /\ lease>0 /\ lease'=0
          /\ UNCHANGED <<inbox,payload,epoch,sent,received,service,writes,active,current,cancelled,crash,stale,unsafe>>

Send == /\ Pending /\ lease>0 /\ lease # crash /\ lease \notin sent
        /\ sent'=sent \cup {lease}
        /\ UNCHANGED <<inbox,payload,epoch,lease,received,service,writes,active,current,cancelled,crash,stale,unsafe>>
\* Any in-flight copy, including an earlier epoch, can arrive first.
Arrive(e) == /\ Pending /\ e \in sent \ received
             /\ received'=received \cup {e}
             /\ service'=IF service="absent" \/ Fault="duplicate" THEN "entered" ELSE service
             /\ inbox'=IF Fault="premature" THEN "completed" ELSE "delivered"
             /\ UNCHANGED <<payload,epoch,lease,sent,writes,active,current,cancelled,crash,stale,unsafe>>

Revoke == /\ Pending /\ active /\ active'=FALSE
          /\ UNCHANGED <<inbox,payload,epoch,lease,sent,received,service,writes,current,cancelled,crash,stale,unsafe>>
Supersede == /\ Pending /\ current /\ writes=0 /\ current'=FALSE
             /\ UNCHANGED <<inbox,payload,epoch,lease,sent,received,service,writes,active,cancelled,crash,stale,unsafe>>
Cancel == /\ Pending /\ ~cancelled /\ writes=0 /\ cancelled'=TRUE
          /\ UNCHANGED <<inbox,payload,epoch,lease,sent,received,service,writes,active,current,crash,stale,unsafe>>
Valid == active /\ current /\ ~cancelled
Decide == /\ Pending /\ service="entered"
          /\ LET allow == (active \/ Fault="auth") /\ ((current /\ ~cancelled) \/ Fault="order")
             IN /\ service'=IF allow THEN "committed" ELSE "denied"
                /\ writes'=IF allow THEN writes+1 ELSE writes
                /\ unsafe'=(unsafe \/ (allow /\ ~Valid))
          /\ UNCHANGED <<inbox,payload,epoch,lease,sent,received,active,current,cancelled,crash,stale>>

Project == /\ Pending /\ service="committed" /\ inbox'="completed" /\ payload'=FALSE /\ lease'=0
           /\ UNCHANGED <<epoch,sent,received,service,writes,active,current,cancelled,crash,stale,unsafe>>
Reject(e) == /\ Pending /\ e # crash /\ e \in received /\ service="denied"
             /\ (lease=e \/ Fault="fence") /\ stale'=(lease#e)
             /\ lease'=0 /\ inbox'="rejected" /\ payload'=FALSE
             /\ UNCHANGED <<epoch,sent,received,service,writes,active,current,cancelled,crash,unsafe>>

Next == \/ Accept \/ Claim \/ Crash \/ Expire \/ Send \/ Revoke \/ Supersede
        \/ Cancel \/ Decide \/ Project
        \/ \E e \in 1..3 : Arrive(e) \/ Reject(e)

Safety == /\ ~unsafe /\ ~stale /\ writes<=1 /\ (Pending <=> payload)
          /\ (cancelled => writes=0) /\ (inbox="completed" => writes=1)
          /\ (inbox="rejected" => writes=0)
NoRecovery == ~(crash=1 /\ epoch>=2 /\ Cardinality(received)>=2 /\ inbox="completed")
=========================================================================

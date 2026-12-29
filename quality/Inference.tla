-------------------------- MODULE Inference --------------------------
\* SPDX-License-Identifier: Apache-2.0
\* A single admission and policy digest. Only a pre-stream refusal can be retried.
\* Checkpoints abstract separate PostgreSQL decisions, not atomic vendor transactions.
EXTENDS Naturals
CONSTANT Fault
VARIABLES phase, denied, held, sends, receipts, refused, lost, again, unsafe
Keys == {"team","role","policy","revision","cancel","agent"}
Init == /\ phase="new" /\ denied={} /\ held=FALSE /\ sends=0 /\ receipts=0
        /\ refused=FALSE /\ lost=FALSE /\ again=FALSE /\ unsafe=FALSE
Withdraw == /\ \E k \in Keys \ denied : denied'=denied \cup {k}
            /\ UNCHANGED <<phase,held,sends,receipts,refused,lost,again,unsafe>>
Valid == denied={} \/ denied={Fault}
Reserve == /\ phase="new" /\ ~held /\ Valid
           /\ held'=TRUE /\ phase'="plan"
           /\ UNCHANGED <<denied,sends,receipts,refused,lost,again,unsafe>>
Throttle == /\ phase \in {"plan","answer"} /\ Valid /\ ~refused
            /\ refused'=TRUE /\ unsafe'=(unsafe \/ denied#{})
            /\ UNCHANGED <<phase,denied,held,sends,receipts,lost,again>>
Send == /\ phase \in {"plan","answer"} /\ Valid
        /\ phase'=IF phase="plan" THEN "read" ELSE "ready"
        /\ sends'=sends+1
        /\ unsafe'=(unsafe \/ denied#{} \/ (phase="answer" /\ receipts#3))
        /\ UNCHANGED <<denied,held,receipts,refused,lost,again>>
Read == /\ phase="read" /\ receipts<3 /\ Valid
        /\ receipts'=receipts+1
        /\ phase'=IF receipts'=3 \/ Fault="partial" THEN "answer" ELSE "read"
        /\ unsafe'=(unsafe \/ denied#{})
        /\ UNCHANGED <<denied,held,sends,refused,lost,again>>
Publish == /\ phase="ready" /\ Valid /\ phase'="done"
           /\ unsafe'=(unsafe \/ denied#{})
           /\ UNCHANGED <<denied,held,sends,receipts,refused,lost,again>>
Crash == /\ held /\ ~lost /\ lost'=TRUE
         /\ phase'=IF phase="done" THEN "done" ELSE "unknown"
         /\ UNCHANGED <<denied,held,sends,receipts,refused,again,unsafe>>
Replay == /\ lost /\ ~again /\ again'=TRUE
          /\ phase'=IF Fault="repeat" /\ phase="unknown" THEN "plan" ELSE phase
          /\ unsafe'=(unsafe \/ (phase="unknown" /\ phase'="plan" /\ sends>0))
          /\ UNCHANGED <<denied,held,sends,receipts,refused,lost>>
Next == Withdraw \/ Reserve \/ Throttle \/ Send \/ Read \/ Publish \/ Crash \/ Replay
Safety == ~unsafe /\ sends<=2 /\ (phase="done" => (held /\ sends=2 /\ receipts=3))
NoRecovery == ~(phase="done" /\ refused /\ lost /\ again)
======================================================================

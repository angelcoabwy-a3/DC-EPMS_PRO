# ADR-025: Role and identity from the session for every approval (DC-EPMS-084)

- Status: accepted
- Date: 2026-12-06
- Deciders: Wilmer Y. Angel Beltran (operator: GO on DC-EPMS-084, all
  approval surfaces at once), Claude (implementation)

## Context and problem statement

ADR-006 rests on one human control: an AI may draft, a qualified person
approves. The approval steps authorised on what the request body said:

- `rbac.require_actor_role` (work-order creation, asset enrichment,
  copilot draft approve / reject, LOTO audit, tech-assist ingest / delete /
  closure, incidents, scenarios, what-if) used **enforce-when-present**:
  a request with no `actor_role` was not gated at all. Approving a copilot
  draft dispatches its commands.
- Work-order approve / reject (`cmms_routes`), procedure activate
  (`procedure_routes`), procedure start / advance / abort and witness
  sign / reject (`main.py`), and the optimizer decisions checked a role
  claimed in the body.
- Identities written to the record (`cet_id`, `operator`, `witness`,
  `operator_id`, `cet_on_duty`) came from the body. The two-person rule of
  the witness engine could be met by one person typing a second name.
- The procedure architect sign / generate resolvers read only the
  `Authorization` header. The HMI authenticates with the httpOnly cookie,
  so with a cookie session they fell back to the body claims.

With the session gate on (Render), every one of these requests carried a
verified session that the gates ignored.

## Decision

1. **`SessionContextMiddleware`** (`backend/auth/session_context.py`),
   mounted in `main.py` after the session gate, extracts the token from
   the header or the cookie on every request, verifies it once and
   publishes the claims in a `ContextVar` (propagated to the thread pool
   of sync routes).
2. **One rule for every gate.** `effective_role(body_role)` returns the
   session's role mapped to the CMMS ladder when there is a session.
   It raises 401 for a present but invalid token, and 401 when the gate is
   on and there is no session. It returns the body claim only in local
   development (no token AND gate off). `effective_identity(body)` does
   the same for the acting person.
3. **Gates updated**: `rbac.require_actor_role` (so every caller above at
   once), `main._require_actor_role`, CMMS approve / reject, copilot draft
   approve / reject identity, procedure generate / activate, the architect
   sign / generate resolvers (`resolve_claims`: header or cookie, never a
   fallback from an invalid token), optimizer approve / reject, LOTO audit
   (`cet_on_duty`), tech-assist closure (`cet_id`), procedure start /
   advance / abort and witness sign / reject identities.
4. **Role ladders** (the platform has two):

   | Session role (IAM) | CMMS / procedure role | Can |
   |---|---|---|
   | L1_OPERATOR | none (rank 0) | view, acknowledge alarms; no CMMS action |
   | L2_TECHNICIAN | TECH_L4 | create WOs, draft MOPs, run LOTO audits, advance / abort procedures |
   | SAFETY_OFFICER | SENIOR_TECH_L5 | approve / reject WOs, promote procedures, sign, witness, approve copilot drafts |
   | FACILITY_MANAGER | SME_L6 | high-risk approvals, optimizer decisions, raw BMS writes |

   A role with no CMMS equivalent maps to a non-empty string of rank 0, so
   every gate DENIES it; it is never read as "no claim".

## Consequences

- Live check with the gate on: a technician who sends `actor_role SME_L6`
  gets 403 on copilot approve and WO approve; a Safety Officer passes the
  gate; a request with no session gets 401. BMS write stays FACILITY_MANAGER
  (ADR-024 lot, DC-EPMS-065).
- The witness two-person rule now needs two real accounts.
- Local development (gate off, no token) keeps the legacy body rules, so
  the existing test floors and the G14 workflow do not change. OT-CTL-04
  reports that mode as a medium finding.
- The role selectors in the HMI (procedure generator) are decorative when
  a session exists; the backend ignores them.
- `tests/test_session_rbac_084.py`: 10 of its 22 tests fail against the
  old gates (the exploits), all pass now.
- L1_OPERATOR loses the CMMS actions it could reach by omitting the claim
  (create a work order, an incident, run a scenario or a what-if). This is
  a policy choice of this ADR; widen the table if operators must log
  incidents.

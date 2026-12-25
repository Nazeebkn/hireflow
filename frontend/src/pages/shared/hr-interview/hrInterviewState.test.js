import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  formatHRInterviewCountdown,
  getHRInterviewDisconnectState,
  getHRInterviewJoinState,
  shouldShowCandidateContactCompany,
} from "./hrInterviewState.js";

const scheduledAt = Date.parse("2030-01-01T10:00:00.000Z");
const scheduledEndAt = Date.parse("2030-01-01T11:00:00.000Z");
const candidateJoinedAt = Date.parse("2030-01-01T10:02:00.000Z");
const companyJoinedAt = Date.parse("2030-01-01T10:03:00.000Z");

function makeInterview(overrides = {}) {
  return {
    scheduled_at: new Date(scheduledAt).toISOString(),
    scheduled_end_at: new Date(scheduledEndAt).toISOString(),
    duration: 60,
    candidate_joined_at: new Date(candidateJoinedAt).toISOString(),
    company_joined_at: new Date(companyJoinedAt).toISOString(),
    status: "SCHEDULED",
    disconnected_participant: null,
    disconnect_deadline: null,
    disconnect_active: false,
    disconnect_grace_expired: false,
    can_leave: false,
    show_disconnect_countdown: false,
    disconnect_message: "",
    ...overrides,
  };
}

describe("HR interview disconnect state", () => {
  // Verify countdown rendering uses the persisted company-specific deadline.
  it("shows a deadline-based company reconnect countdown to the candidate", () => {
    const now = scheduledAt + 10 * 60 * 1000;
    const interview = makeInterview({
      disconnected_participant: "company",
      disconnect_deadline: new Date(now + 5 * 60 * 1000).toISOString(),
      company_disconnect_deadline: new Date(now + 5 * 60 * 1000).toISOString(),
      disconnect_active: true,
      show_disconnect_countdown: true,
      disconnect_message: "Company disconnected. Wait up to 5 minutes.",
    });

    const state = getHRInterviewDisconnectState(interview, "candidate", now + 1000);

    assert.equal(state.showWaiting, true);
    assert.equal(state.showCountdown, true);
    assert.equal(state.countdown, "04:59");
    assert.equal(state.canLeave, false);
  });

  it("hides the candidate countdown when the backend reports company rejoined", () => {
    const interview = makeInterview();

    const state = getHRInterviewDisconnectState(
      interview,
      "candidate",
      scheduledAt + 10 * 60 * 1000,
    );

    assert.equal(state.showWaiting, false);
    assert.equal(state.showCountdown, false);
    assert.equal(state.countdown, null);
  });

  it("enables candidate leave only after company disconnect grace expires", () => {
    const deadline = scheduledAt + 15 * 60 * 1000;
    const interview = makeInterview({
      disconnected_participant: "company",
      disconnect_deadline: new Date(deadline).toISOString(),
      show_disconnect_countdown: true,
      can_leave: true,
      disconnect_grace_expired: true,
      disconnect_message:
        "The company couldn't rejoin the interview. You can now leave this room. The company will contact you.",
    });

    const beforeExpiry = getHRInterviewDisconnectState(
      { ...interview, can_leave: false, disconnect_grace_expired: false },
      "candidate",
      deadline - 1000,
    );
    const afterExpiry = getHRInterviewDisconnectState(
      interview,
      "candidate",
      deadline,
    );

    assert.equal(beforeExpiry.showLeaveAction, false);
    assert.equal(afterExpiry.showLeaveAction, true);
    assert.equal(afterExpiry.message, interview.disconnect_message);
  });

  // Verify the candidate's independent deadline drives the company view.
  it("shows a deadline-based candidate reconnect countdown to the company", () => {
    const now = scheduledAt + 10 * 60 * 1000;
    const interview = makeInterview({
      disconnected_participant: "candidate",
      disconnect_deadline: new Date(now + 5 * 60 * 1000).toISOString(),
      candidate_disconnect_deadline: new Date(now + 5 * 60 * 1000).toISOString(),
      disconnect_active: true,
      show_disconnect_countdown: true,
      disconnect_message: "Candidate disconnected. Wait up to 5 minutes.",
    });

    const state = getHRInterviewDisconnectState(interview, "company", now + 1000);

    assert.equal(state.showCountdown, true);
    assert.equal(state.waitingForLabel, "candidate");
    assert.equal(state.countdown, "04:59");
  });

  it("hides the company countdown when the backend clears a candidate disconnect", () => {
    const state = getHRInterviewDisconnectState(
      makeInterview(),
      "company",
      scheduledAt + 10 * 60 * 1000,
    );

    assert.equal(state.showWaiting, false);
    assert.equal(state.countdown, null);
  });

  it("enables company leave only when candidate timeout state allows it", () => {
    const deadline = scheduledAt + 15 * 60 * 1000;
    const interview = makeInterview({
      status: "MISSED",
      disconnected_participant: "candidate",
      disconnect_deadline: new Date(deadline).toISOString(),
      disconnect_grace_expired: true,
      can_leave: true,
      disconnect_message:
        "The candidate did not rejoin within 5 minutes. The interview is MISSED; you can now leave.",
    });

    const state = getHRInterviewDisconnectState(
      interview,
      "company",
      deadline,
    );

    assert.equal(state.showLeaveAction, true);
    assert.match(state.message, /MISSED/);
  });

  it("keeps candidate leave eligibility sticky after the company reconnects", () => {
    const interview = makeInterview({
      disconnected_participant: "company",
      disconnect_grace_expired: true,
      can_leave: true,
      disconnect_message:
        "The company couldn't rejoin the interview. You can now leave this room. The company will contact you.",
    });

    const state = getHRInterviewDisconnectState(
      interview,
      "candidate",
      scheduledAt + 20 * 60 * 1000,
    );

    assert.equal(state.showCountdown, false);
    assert.equal(state.showLeaveAction, true);
  });

  it("derives countdown from the persisted deadline without changing it on refresh", () => {
    const deadline = scheduledAt + 15 * 60 * 1000;
    const interview = makeInterview({
      disconnected_participant: "company",
      disconnect_deadline: new Date(deadline).toISOString(),
      show_disconnect_countdown: true,
    });
    const first = getHRInterviewDisconnectState(
      interview,
      "candidate",
      deadline - 60 * 1000,
    );
    const afterRerender = getHRInterviewDisconnectState(
      { ...interview },
      "candidate",
      deadline - 59 * 1000,
    );

    assert.equal(first.countdown, "01:00");
    assert.equal(afterRerender.countdown, "00:59");
    assert.equal(interview.disconnect_deadline, new Date(deadline).toISOString());
  });

  it("clamps expired and invalid countdown values safely", () => {
    assert.equal(formatHRInterviewCountdown(-1), "00:00");
    assert.equal(formatHRInterviewCountdown(Number.NaN), null);

    const state = getHRInterviewDisconnectState(
      makeInterview({
        disconnect_deadline: "not-a-date",
        show_disconnect_countdown: true,
      }),
      "candidate",
      scheduledAt,
    );

    assert.equal(state.showCountdown, false);
    assert.equal(state.countdown, null);
  });

  it("waits for the local clock before rendering a countdown", () => {
    const state = getHRInterviewDisconnectState(
      makeInterview({
        disconnect_deadline: new Date(scheduledAt + 5 * 60 * 1000).toISOString(),
        show_disconnect_countdown: true,
      }),
      "candidate",
      null,
    );

    assert.equal(state.showWaiting, true);
    assert.equal(state.showCountdown, false);
    assert.equal(state.countdown, null);
  });
});

describe("HR interview join and contact eligibility", () => {
  it("allows both attendees to rejoin until the scheduled end", () => {
    const interview = makeInterview();
    const now = scheduledAt + 20 * 60 * 1000;

    assert.equal(
      getHRInterviewJoinState(interview, "candidate", now).canRejoin,
      true,
    );
    assert.equal(
      getHRInterviewJoinState(interview, "company", now).canRejoin,
      true,
    );
    assert.equal(
      getHRInterviewJoinState(interview, "candidate", scheduledEndAt).canJoin,
      false,
    );
  });

  // Candidate timeout is terminal for both dashboard roles.
  it("blocks both participants' rejoin after candidate disconnect timeout", () => {
    const interview = makeInterview({
      status: "MISSED",
      disconnected_participant: "candidate",
      disconnect_grace_expired: true,
      can_leave: true,
    });
    const now = scheduledAt + 20 * 60 * 1000;

    assert.equal(
      getHRInterviewJoinState(interview, "candidate", now).canJoin,
      false,
    );
    assert.equal(
      getHRInterviewJoinState(interview, "company", now).canRejoin,
      false,
    );
  });

  // Reschedule follows the five-minute deadline, not scheduled end.
  it("enables Reschedule at company disconnect expiry", () => {
    const deadline = scheduledAt + 15 * 60 * 1000;
    const interview = makeInterview({
      disconnected_participant: "company",
      company_disconnect_started_at: new Date(
        deadline - 5 * 60 * 1000,
      ).toISOString(),
      company_disconnect_deadline: new Date(deadline).toISOString(),
      can_reschedule: false,
    });

    const stateBeforeDeadline = getHRInterviewJoinState(
      interview,
      "company",
      deadline - 1,
    );
    const stateAtExpiry = getHRInterviewJoinState(
      {
        ...interview,
        company_disconnect_grace_expired_at: new Date(
          deadline,
        ).toISOString(),
        can_rejoin: false,
        can_reschedule: true,
      },
      "company",
      deadline,
    );

    assert.equal(stateBeforeDeadline.canReschedule, false);
    assert.equal(stateAtExpiry.canReschedule, true);
    assert.ok(scheduledEndAt > deadline);
  });

  it("does not enable Reschedule after the company reconnects within five minutes", () => {
    const deadline = scheduledAt + 15 * 60 * 1000;
    const interview = makeInterview({
      disconnected_participant: null,
      company_disconnect_started_at: null,
      company_disconnect_deadline: null,
      company_disconnect_grace_expired_at: null,
      can_reschedule: false,
    });

    const state = getHRInterviewJoinState(
      interview,
      "company",
      deadline + 1,
    );

    assert.equal(state.canReschedule, false);
  });

  it("does not restore Rejoin from a stale response after the company deadline", () => {
    const deadline = scheduledAt + 15 * 60 * 1000;
    const interview = makeInterview({
      disconnected_participant: "company",
      company_disconnect_deadline: new Date(deadline).toISOString(),
      can_rejoin: true,
    });

    const state = getHRInterviewJoinState(
      interview,
      "company",
      deadline + 1,
    );

    assert.equal(state.canRejoin, false);
    assert.equal(state.canJoin, false);
  });

  it("keeps candidate timeout terminal without Contact Company or Reschedule", () => {
    const deadline = scheduledAt + 15 * 60 * 1000;
    const interview = makeInterview({
      status: "MISSED",
      disconnected_participant: "candidate",
      candidate_disconnect_deadline: new Date(deadline).toISOString(),
      candidate_disconnect_grace_expired_at: new Date(deadline).toISOString(),
      can_rejoin: false,
      can_contact_company: false,
      can_reschedule: true,
    });

    const candidateState = getHRInterviewJoinState(
      interview,
      "candidate",
      deadline,
    );
    const companyState = getHRInterviewJoinState(
      interview,
      "company",
      deadline,
    );

    assert.equal(candidateState.canJoin, false);
    assert.equal(candidateState.canContactCompany, false);
    assert.equal(companyState.canRejoin, false);
    assert.equal(companyState.canReschedule, false);
  });

  it("does not turn a candidate disconnect deadline into company disconnect eligibility", () => {
    const deadline = scheduledAt + 15 * 60 * 1000;
    const interview = makeInterview({
      disconnected_participant: "candidate",
      candidate_disconnect_deadline: new Date(deadline).toISOString(),
      can_rejoin: true,
      can_contact_company: false,
      can_reschedule: false,
    });

    const candidateState = getHRInterviewJoinState(
      interview,
      "candidate",
      deadline - 1000,
    );
    const companyState = getHRInterviewJoinState(
      interview,
      "company",
      deadline - 1000,
    );

    assert.equal(candidateState.canContactCompany, false);
    assert.equal(companyState.canReschedule, false);
  });

  it("keeps candidate and company countdown deadlines independent", () => {
    const now = scheduledAt + 10 * 60 * 1000;
    const candidateDeadline = now + 5 * 60 * 1000;
    const companyDeadline = now + 2 * 60 * 1000;
    const interview = makeInterview({
      disconnected_participant: "candidate",
      disconnect_deadline: new Date(candidateDeadline).toISOString(),
      candidate_disconnect_deadline: new Date(candidateDeadline).toISOString(),
      company_disconnect_deadline: new Date(companyDeadline).toISOString(),
      show_disconnect_countdown: true,
    });

    const state = getHRInterviewDisconnectState(interview, "company", now);

    assert.equal(state.deadline, candidateDeadline);
    assert.equal(state.countdown, "05:00");
  });

  it("keeps candidate Contact Company available after grace only for an on-time candidate no-show", () => {
    const interview = makeInterview({
      company_joined_at: null,
    });
    const afterGrace = scheduledAt + 6 * 60 * 1000;

    assert.equal(
      shouldShowCandidateContactCompany(interview, afterGrace),
      true,
    );
    assert.equal(
      shouldShowCandidateContactCompany(
        { ...interview, candidate_joined_at: null },
        afterGrace,
      ),
      false,
    );
    assert.equal(
      shouldShowCandidateContactCompany(
        { ...interview, company_joined_at: new Date(afterGrace).toISOString() },
        afterGrace,
      ),
      false,
    );
  });
});

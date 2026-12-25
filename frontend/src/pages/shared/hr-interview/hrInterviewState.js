const INITIAL_GRACE_MS = 5 * 60 * 1000;
const COMPANY_EARLY_JOIN_MS = 10 * 60 * 1000;

function getTimestamp(value) {
  if (typeof value === "number") {
    return Number.isFinite(value) ? value : null;
  }

  if (typeof value !== "string" || value.length === 0) {
    return null;
  }

  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) ? timestamp : null;
}

export function formatHRInterviewCountdown(milliseconds) {
  if (!Number.isFinite(milliseconds)) return null;

  const totalSeconds = Math.ceil(Math.max(0, milliseconds) / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;

  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

export function getHRInterviewDisconnectState(
  interview,
  participant,
  now = Date.now(),
) {
  // ===== START: PART 3 - DISCONNECT POLICY SELECTION =====
  // Keep Candidate and Company recovery deadlines independent.
  const disconnectedParticipant =
    interview?.disconnected_participant === "candidate" ||
    interview?.disconnected_participant === "company"
      ? interview.disconnected_participant
      : null;
  const selectedParticipant =
    interview?.status === "MISSED" &&
    (interview?.candidate_disconnect_grace_expired_at ||
      disconnectedParticipant === "candidate")
      ? "candidate"
      : disconnectedParticipant;
  const deadline =
    getTimestamp(
      selectedParticipant
        ? interview?.[`${selectedParticipant}_disconnect_deadline`]
        : null,
    ) ??
    getTimestamp(interview?.disconnect_deadline);
  const hasCurrentTime = Number.isFinite(now);
  const locallyExpired =
    deadline !== null && hasCurrentTime && now >= deadline;
  const participantExpiredAt = getTimestamp(
    interview?.[`${selectedParticipant}_disconnect_grace_expired_at`],
  );
  const deadlineExpired =
    Boolean(participantExpiredAt || interview?.disconnect_grace_expired) ||
    locallyExpired;
  const canLeave = Boolean(interview?.can_leave);
  const hasCountdownState = Boolean(interview?.show_disconnect_countdown);
  const showWaiting = hasCountdownState && !deadlineExpired;
  const showCountdown = showWaiting && deadline !== null && hasCurrentTime;

  return {
    deadline,
    deadlineExpired,
    canLeave,
    showWaiting,
    showCountdown,
    countdown: showCountdown
      ? formatHRInterviewCountdown(deadline - now)
      : null,
    waitingForBackend:
      hasCountdownState && deadlineExpired && !canLeave,
    showLeaveAction: canLeave && Boolean(interview?.disconnect_message),
    message: interview?.disconnect_message || "",
    waitingForLabel:
      selectedParticipant ||
      (participant === "company" ? "candidate" : "company"),
  };
  // ===== END: PART 3 - DISCONNECT POLICY SELECTION =====
}

export function getHRInterviewJoinState(
  interview,
  participant,
  now = Date.now(),
) {
  // Keep dashboard actions aligned with backend eligibility and timeout policy.
  const scheduledAt = getTimestamp(interview?.scheduled_at);
  const scheduledEndAt = getTimestamp(interview?.scheduled_end_at);
  const graceDeadline =
    scheduledAt === null ? null : scheduledAt + INITIAL_GRACE_MS;
  const candidateJoinedAt = getTimestamp(interview?.candidate_joined_at);
  const companyJoinedAt = getTimestamp(interview?.company_joined_at);
  const candidateJoinedWithinGrace =
    graceDeadline !== null &&
    candidateJoinedAt !== null &&
    candidateJoinedAt <= graceDeadline;
  const companyJoinedWithinGrace =
    graceDeadline !== null &&
    companyJoinedAt !== null &&
    companyJoinedAt <= graceDeadline;
  const bothJoinedWithinGrace =
    candidateJoinedWithinGrace && companyJoinedWithinGrace;
  const candidateDisconnectDeadline =
    getTimestamp(interview?.candidate_disconnect_deadline) ??
    (interview?.disconnected_participant === "candidate"
      ? getTimestamp(interview?.disconnect_deadline)
      : null);
  const candidateDisconnectExpiredAt = getTimestamp(
    interview?.candidate_disconnect_grace_expired_at,
  );
  const candidateDisconnectTimedOut =
    interview?.status === "MISSED" ||
    Boolean(candidateDisconnectExpiredAt) ||
    (candidateDisconnectDeadline !== null &&
      Number.isFinite(now) &&
      now >= candidateDisconnectDeadline);
  const companyDisconnectDeadline =
    getTimestamp(interview?.company_disconnect_deadline) ??
    (interview?.disconnected_participant === "company"
      ? getTimestamp(interview?.disconnect_deadline)
      : null);
  const companyDisconnectExpiredAt = getTimestamp(
    interview?.company_disconnect_grace_expired_at,
  );
  const companyDisconnectTimedOut =
    Boolean(companyDisconnectExpiredAt) ||
    (companyDisconnectDeadline !== null &&
      Number.isFinite(now) &&
      now >= companyDisconnectDeadline);
  const backendCanRejoin =
    typeof interview?.can_rejoin === "boolean"
      ? interview.can_rejoin
      : interview?.status === "SCHEDULED";
  // ===== START: PART 3 - RECOVERY REJOIN ELIGIBILITY =====
  const canRejoin =
    backendCanRejoin &&
    bothJoinedWithinGrace &&
    scheduledEndAt !== null &&
    now < scheduledEndAt &&
    ["SCHEDULED", "IN_PROGRESS"].includes(interview?.status) &&
    !candidateDisconnectTimedOut &&
    !(participant === "candidate" && companyDisconnectTimedOut) &&
    !(participant === "company" && candidateDisconnectTimedOut) &&
    !(participant === "company" && companyDisconnectTimedOut);
  // ===== END: PART 3 - RECOVERY REJOIN ELIGIBILITY =====

  const initialJoinWindowStart =
    scheduledAt === null
      ? null
      : scheduledAt -
        (participant === "company" ? COMPANY_EARLY_JOIN_MS : 0);
  const canJoinInitial =
    interview?.status === "SCHEDULED" &&
    !candidateDisconnectTimedOut &&
    !companyDisconnectTimedOut &&
    initialJoinWindowStart !== null &&
    graceDeadline !== null &&
    now >= initialJoinWindowStart &&
    now <= graceDeadline;

  return {
    canJoin: canJoinInitial || canRejoin,
    canJoinInitial,
    canRejoin,
    canContactCompany:
      participant === "candidate" &&
      shouldShowCandidateContactCompany(interview, now),
    // Backend can_reschedule becomes authoritative at Company disconnect expiry.
    canReschedule:
      participant === "company" &&
      interview?.can_reschedule === true &&
      interview?.status !== "MISSED" &&
      !candidateDisconnectTimedOut,
    scheduledEndAt,
    graceDeadline,
    candidateJoinedWithinGrace,
    companyJoinedWithinGrace,
    bothJoinedWithinGrace,
    candidateDisconnectTimedOut,
  };
}

export function shouldShowCandidateContactCompany(
  interview,
  now = Date.now(),
) {
  // Dashboard eligibility comes from the API, not the scheduled start time.
  if (typeof interview?.can_contact_company === "boolean") {
    return (
      interview.can_contact_company &&
      interview.status !== "MISSED" &&
      !interview.contact_company_email_sent_at
    );
  }

  const scheduledAt = getTimestamp(interview?.scheduled_at);
  if (
    scheduledAt === null ||
    !["SCHEDULED", "HR_NO_SHOW"].includes(interview?.status) ||
    !interview?.candidate_joined_at ||
    interview?.company_joined_at
  ) {
    return false;
  }

  const candidateJoinedAt = getTimestamp(interview.candidate_joined_at);
  const graceDeadline = scheduledAt + INITIAL_GRACE_MS;

  return (
    candidateJoinedAt !== null &&
    candidateJoinedAt <= graceDeadline &&
    now >= graceDeadline
  );
}

import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { DisconnectReason, Room, RoomEvent, Track } from "livekit-client";

import { toast } from "sonner";
import CandidateDashboardHeader from "../../../components/candidate/dashboard/CandidateDashboardHeader";
import { CheckCircle2 } from "lucide-react";
import HRInterviewReportModal from "../../../components/company/hr-interview/HRInterviewReportModal";

import {
  getCandidateHRInterviewToken,
  getCandidateHRInterviews,
  contactCompanyForHRInterview,
} from "../../../services/candidate/candidateHRInterviewService";

import {
  getCompanyHRInterviewToken,
  getCompanyHRInterviews,
} from "../../../services/company/hrInterviewService";
import {
  getHRInterviewDisconnectState,
} from "./hrInterviewState.js";

function VideoTile({ mediaTrack }) {
  const videoRef = useRef(null);

  useEffect(() => {
    const element = videoRef.current;

    if (!element || !mediaTrack.track) return;

    mediaTrack.track.attach(element);

    return () => {
      mediaTrack.track.detach(element);
    };
  }, [mediaTrack.track]);

  return (
    <div className="relative flex min-h-[240px] items-center justify-center overflow-hidden rounded-xl bg-gray-900">
      <video
        ref={videoRef}
        autoPlay
        playsInline
        muted={mediaTrack.isLocal}
        className="h-full w-full object-cover"
      />

      <div className="absolute bottom-3 left-3 rounded-md bg-black/60 px-3 py-1 text-sm text-white">
        {mediaTrack.name}
        {mediaTrack.isLocal ? " (You)" : ""}
      </div>
    </div>
  );
}

function AudioOutput({ track }) {
  const containerRef = useRef(null);

  useEffect(() => {
    if (!containerRef.current || !track) return;

    const audioElement = track.attach();

    audioElement.autoplay = true;
    audioElement.style.display = "none";

    containerRef.current.appendChild(audioElement);

    return () => {
      track.detach(audioElement);
      audioElement.remove();
    };
  }, [track]);

  return <div ref={containerRef} />;
}

function getDisconnectErrorMessage(reason) {
  const reasonName =
    reason === null || reason === undefined
      ? null
      : typeof reason === "number"
        ? DisconnectReason[reason] || String(reason)
        : String(reason);

  const messageByReason = {
    [DisconnectReason.DUPLICATE_IDENTITY]:
      "This account connected to the interview from another session.",
    [DisconnectReason.PARTICIPANT_REMOVED]:
      "You were removed from the interview room.",
    [DisconnectReason.ROOM_CLOSED]: "The interview room was closed.",
    [DisconnectReason.ROOM_DELETED]: "The interview room was closed.",
    [DisconnectReason.SERVER_SHUTDOWN]:
      "The video service shut down the interview connection.",
    [DisconnectReason.CONNECTION_TIMEOUT]:
      "The video service timed out the interview connection.",
    [DisconnectReason.MEDIA_FAILURE]:
      "The video connection failed while handling media.",
  };
  const message =
    messageByReason[reason] || "The interview room connection ended.";

  return reasonName
    ? `${message} LiveKit reason: ${reasonName}. You can retry the connection.`
    : `${message} You can retry the connection.`;
}

function HRInterviewRoom({ showCandidateNotifications = false }) {
  const { interviewId } = useParams();
  const navigate = useNavigate();
  const location = useLocation();

  const roomRef = useRef(null);
  const retryInProgressRef = useRef(false);
  const retryGenerationRef = useRef(0);
  const connectionGenerationRef = useRef(0);
  const disconnectPromiseRef = useRef(null);

  const authenticatedUser =
    JSON.parse(localStorage.getItem("user")) ||
    JSON.parse(sessionStorage.getItem("user"));
  const isCompany =
    location.pathname.startsWith("/company/") &&
    authenticatedUser?.role === "COMPANY";

  const [loading, setLoading] = useState(true);
  const [connecting, setConnecting] = useState(false);
  const [error, setError] = useState("");
  const [connectionStatus, setConnectionStatus] = useState("Connecting");
  const [connectionAttempt, setConnectionAttempt] = useState(0);
  const [terminalDisconnectError, setTerminalDisconnectError] =
    useState(false);
  const [roomConnected, setRoomConnected] = useState(false);
  const [otherParticipantConnected, setOtherParticipantConnected] =
    useState(false);
  const [interviewInfo, setInterviewInfo] = useState(null);
  const [interviewInfoLoaded, setInterviewInfoLoaded] = useState(false);
  const [completionConfirmed, setCompletionConfirmed] = useState(false);
  const [countdownNow, setCountdownNow] = useState(null);
  const [showContactModal, setShowContactModal] = useState(false);
  const [sendingContactEmail, setSendingContactEmail] = useState(false);
  const [showReportModal, setShowReportModal] = useState(false);
  const interviewInfoRefreshInFlightRef = useRef(false);
  const interviewInfoPollingIntervalRef = useRef(null);
  const interviewInfoRef = useRef(null);
  // ===== START: PART 3 - STALE RESPONSE GUARD =====
  const interviewInfoRequestVersionRef = useRef(0);
  // ===== END: PART 3 - STALE RESPONSE GUARD =====
  const isMountedRef = useRef(false);
  const completionTransitionStartedRef = useRef(false);
  const roomWasConnectedRef = useRef(false);
  const disconnectExpiryRefreshDeadlineRef = useRef(null);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const stopInterviewPolling = useCallback(() => {
    if (interviewInfoPollingIntervalRef.current !== null) {
      window.clearInterval(interviewInfoPollingIntervalRef.current);
      interviewInfoPollingIntervalRef.current = null;
    }
  }, []);

  const disconnectRoom = useCallback(async (room = roomRef.current) => {
    if (!room) return true;

    const pendingCleanup = disconnectPromiseRef.current;
    if (pendingCleanup?.room === room) {
      return pendingCleanup.promise;
    }

    const cleanupPromise = (async () => {
      try {
        room.removeAllListeners();
        await room.disconnect();
        if (roomRef.current === room) {
          roomRef.current = null;
        }
        return true;
      } catch (disconnectError) {
        console.error(
          "Failed to disconnect from HR interview room:",
          disconnectError,
        );
        return false;
      }
    })();

    disconnectPromiseRef.current = {
      room,
      promise: cleanupPromise,
    };

    try {
      return await cleanupPromise;
    } finally {
      if (disconnectPromiseRef.current?.promise === cleanupPromise) {
        disconnectPromiseRef.current = null;
      }
    }
  }, []);

  const showCompletionScreen = useCallback(
    async (completedInterview, showSuccessToast = false) => {
      if (completionTransitionStartedRef.current) return;

      completionTransitionStartedRef.current = true;
      stopInterviewPolling();

      if (showSuccessToast) {
        toast.success(
          isCompany
            ? "HR Interview completed successfully."
            : "Your HR Interview report is ready.",
        );
      }

      interviewInfoRef.current = completedInterview;
      setRoomConnected(false);
      setCompletionConfirmed(true);
      await disconnectRoom();
    },
    [disconnectRoom, isCompany, stopInterviewPolling],
  );

  const refreshInterviewInfo = useCallback(async () => {
    if (
      completionTransitionStartedRef.current ||
      interviewInfoRefreshInFlightRef.current
    ) {
      return null;
    }
    // ===== START: PART 3 - STALE RESPONSE GUARD =====
    const requestVersion =
      ++interviewInfoRequestVersionRef.current;
    // ===== END: PART 3 - STALE RESPONSE GUARD =====
    interviewInfoRefreshInFlightRef.current = true;

    try {
      const response = isCompany
        ? await getCompanyHRInterviews()
        : await getCandidateHRInterviews();

      const interviews = isCompany
        ? [
            ...(response?.scheduled || []),
            ...(response?.missed || []),
            ...(response?.completed || []),
            ...(response?.cancelled || []),
          ]
        : Array.isArray(response)
          ? response
          : response?.results || [];

      const currentInterview = interviews.find(
        (item) => Number(item.id) === Number(interviewId),
      );

      // ===== START: PART 3 - STALE RESPONSE GUARD =====
      if (
        requestVersion !== interviewInfoRequestVersionRef.current ||
        completionTransitionStartedRef.current
      ) {
        return null;
      }
      // ===== END: PART 3 - STALE RESPONSE GUARD =====

      interviewInfoRef.current = currentInterview || null;

      if (
        isMountedRef.current &&
        !completionTransitionStartedRef.current &&
        currentInterview
      ) {
        setInterviewInfo((previous) => {
          const nextInterview = {
            ...previous,
            ...currentInterview,
          };

          if (previous?.status === "COMPLETED") {
            nextInterview.status = "COMPLETED";
          }

          return nextInterview;
        });
      }

      return currentInterview || null;
    } catch (err) {
      console.error("Failed to refresh HR interview status:", err);
      return null;
    } finally {
      interviewInfoRefreshInFlightRef.current = false;
      if (isMountedRef.current) setInterviewInfoLoaded(true);
    }
  }, [interviewId, isCompany]);

  useEffect(() => {
    let active = true;

    const refresh = () => {
      if (active && !completionTransitionStartedRef.current) {
        void refreshInterviewInfo();
      }
    };

    refresh();
    const interval = window.setInterval(refresh, 5000);
    interviewInfoPollingIntervalRef.current = interval;

    return () => {
      active = false;
      window.clearInterval(interval);
      if (interviewInfoPollingIntervalRef.current === interval) {
        interviewInfoPollingIntervalRef.current = null;
      }
    };
  }, [refreshInterviewInfo]);

  useEffect(() => {
    const initialTimer = window.setTimeout(() => {
      setCountdownNow(Date.now());
    }, 0);
    const interval = window.setInterval(() => {
      setCountdownNow(Date.now());
    }, 1000);

    return () => {
      window.clearTimeout(initialTimer);
      window.clearInterval(interval);
    };
  }, []);

  useEffect(() => {
    // ===== START: PART 3 - PARTICIPANT SPECIFIC DEADLINE =====
    // Candidate and Company recovery use their own participant-specific deadlines.
    const participantField = isCompany
      ? "company_disconnect_deadline"
      : "candidate_disconnect_deadline";
    const participantStartedField = isCompany
      ? "company_disconnect_started_at"
      : "candidate_disconnect_started_at";
    const participantCycleActive =
      interviewInfo?.[participantStartedField] &&
      interviewInfo?.[participantField];
    const legacyFallback =
      interviewInfo?.disconnected_participant ===
        (isCompany ? "company" : "candidate")
        ? interviewInfo?.disconnect_deadline
        : null;
    const deadlineValue =
      participantCycleActive
        ? interviewInfo[participantField]
        : legacyFallback;
    // ===== END: PART 3 - PARTICIPANT SPECIFIC DEADLINE =====
    if (!deadlineValue) {
      disconnectExpiryRefreshDeadlineRef.current = null;
      return;
    }

    const deadline = new Date(deadlineValue).getTime();
    if (
      Number.isNaN(deadline) ||
      countdownNow === null ||
      countdownNow < deadline ||
      disconnectExpiryRefreshDeadlineRef.current === deadlineValue
    ) {
      return;
    }

    disconnectExpiryRefreshDeadlineRef.current = deadlineValue;
    void refreshInterviewInfo();
  }, [
    countdownNow,
    isCompany,
    interviewInfo,
    refreshInterviewInfo,
  ]);

  const scheduledTime = interviewInfo?.scheduled_at
    ? new Date(interviewInfo.scheduled_at).getTime()
    : null;

  const noShowDeadline =
    scheduledTime !== null ? scheduledTime + 5 * 60 * 1000 : null;

  const remainingTime =
    noShowDeadline !== null && countdownNow !== null
      ? Math.max(0, noShowDeadline - countdownNow)
      : null;

  const countdownMinutes = Math.floor((remainingTime ?? 0) / 60000);
  const countdownSeconds = Math.floor(((remainingTime ?? 0) % 60000) / 1000);

  const formattedCountdown = `${String(countdownMinutes).padStart(2, "0")}:${String(countdownSeconds).padStart(2, "0")}`;

  const candidateJoinedAt = interviewInfo?.candidate_joined_at
    ? new Date(interviewInfo.candidate_joined_at).getTime()
    : null;

  const companyJoinedAt = interviewInfo?.company_joined_at
    ? new Date(interviewInfo.company_joined_at).getTime()
    : null;

  const candidateJoinedWithinGrace =
    noShowDeadline !== null &&
    candidateJoinedAt !== null &&
    candidateJoinedAt <= noShowDeadline;

  const companyJoinedWithinGrace =
    noShowDeadline !== null &&
    companyJoinedAt !== null &&
    companyJoinedAt <= noShowDeadline;

  const showCandidateNoShow =
    isCompany &&
    noShowDeadline !== null &&
    countdownNow !== null &&
    countdownNow >= noShowDeadline &&
    !candidateJoinedWithinGrace;

  const showCompanyNoShow =
    !isCompany &&
    noShowDeadline !== null &&
    countdownNow !== null &&
    countdownNow >= noShowDeadline &&
    candidateJoinedWithinGrace &&
    !companyJoinedAt;

  const contactEmailAlreadySent = Boolean(
    interviewInfo?.contact_company_email_sent_at,
  );

  const disconnectView = getHRInterviewDisconnectState(
    interviewInfo,
    isCompany ? "company" : "candidate",
    countdownNow,
  );
  const showDisconnectWaiting =
    disconnectView.showWaiting && !otherParticipantConnected;
  const hasDisconnectState = Boolean(
    interviewInfo?.disconnected_participant ||
      interviewInfo?.disconnect_active ||
      disconnectView.deadlineExpired,
  );
  // ===== START: PART 3 - COMPLETE INTERVIEW ELIGIBILITY =====
  const canSubmitInterviewReport =
    isCompany &&
    ["SCHEDULED", "HR_NO_SHOW", "MISSED", "IN_PROGRESS"].includes(
      interviewInfo?.status,
    ) &&
    Boolean(interviewInfo?.application_id) &&
    Boolean(interviewInfo?.candidate_joined_at) &&
    Boolean(interviewInfo?.company_joined_at) &&
    !hasDisconnectState;
  // ===== END: PART 3 - COMPLETE INTERVIEW ELIGIBILITY =====

  console.log("HR INTERVIEW DEBUG:", {
  isCompany,
  status: interviewInfo?.status,
  application_id: interviewInfo?.application_id,
  candidate_joined_at: interviewInfo?.candidate_joined_at,
  company_joined_at: interviewInfo?.company_joined_at,
});

  const handleReportSubmitted = async (response) => {
    const completedInterview = response?.interview;

    if (completedInterview?.status !== "COMPLETED") {
      throw new Error("The server did not confirm interview completion.");
    }

    setInterviewInfo((previous) => ({
      ...previous,
      ...completedInterview,
    }));
    interviewInfoRef.current = completedInterview;
    setShowReportModal(false);
    await showCompletionScreen(completedInterview, true);
  };

  useEffect(() => {
    if (interviewInfo?.status !== "COMPLETED") return;
    if (!isCompany && interviewInfo?.report_status !== "SUBMITTED") return;

    void showCompletionScreen(
      interviewInfo,
      !isCompany && roomWasConnectedRef.current,
    );
  }, [
    interviewInfo,
    isCompany,
    showCompletionScreen,
  ]);

  const handleContactCompany = async () => {
    if (sendingContactEmail || contactEmailAlreadySent) return;

    try {
      setSendingContactEmail(true);

      await contactCompanyForHRInterview(interviewId);

      setInterviewInfo((previous) => ({
        ...previous,
        contact_company_email_sent_at: new Date().toISOString(),
      }));

      setShowContactModal(false);
      toast.success("Company has been notified successfully.");
    } catch (error) {
      toast.error(
        error.response?.data?.detail ||
          error.response?.data?.message ||
          "Unable to send email. Please try again.",
      );
    } finally {
      setSendingContactEmail(false);
    }
  };

  const [mediaTracks, setMediaTracks] = useState([]);
  const [microphoneEnabled, setMicrophoneEnabled] = useState(true);
  const [cameraEnabled, setCameraEnabled] = useState(true);

  const syncTracks = useCallback((room) => {
    if (!room) return;

    const tracks = [];

    const addParticipantTracks = (participant, isLocal) => {
      participant.trackPublications.forEach((publication) => {
        const track = publication.track;

        if (!track) return;

        if (track.kind === Track.Kind.Video) {
          tracks.push({
            id: `${participant.identity}-${publication.trackSid}`,
            track,
            identity: participant.identity,
            name: participant.name || participant.identity,
            isLocal,
          });
        }
      });
    };

    addParticipantTracks(room.localParticipant, true);

    room.remoteParticipants.forEach((participant) => {
      addParticipantTracks(participant, false);
    });

    setMediaTracks(tracks);
  }, []);

  const syncParticipantPresence = useCallback((room) => {
    if (!room) return;

    setOtherParticipantConnected(room.remoteParticipants.size > 0);
  }, []);

  useEffect(() => {
    let active = true;
    const generation = ++connectionGenerationRef.current;
    const retryGeneration = retryGenerationRef.current;
    const isCurrentAttempt = () =>
      active && connectionGenerationRef.current === generation;

    const connectToRoom = async () => {
      if (!interviewInfoLoaded) return;

      const currentInterview = interviewInfoRef.current;
      if (
        currentInterview?.status === "COMPLETED" &&
        (isCompany || currentInterview.report_status === "SUBMITTED")
      ) {
        setLoading(false);
        setConnecting(false);
        if (retryGeneration === retryGenerationRef.current) {
          retryInProgressRef.current = false;
        }
        return;
      }

      let room;

      try {
        if (!interviewId) {
          throw new Error("Invalid HR interview ID.");
        }

        setLoading(true);
        setConnectionStatus("Connecting");
        setRoomConnected(false);
        setError("");

        if (roomRef.current) {
          const previousRoomCleaned = await disconnectRoom(roomRef.current);
          if (!isCurrentAttempt()) return;
          if (!previousRoomCleaned) {
            throw new Error(
              "The previous interview connection could not be closed.",
            );
          }
        }

        const tokenData = isCompany
          ? await getCompanyHRInterviewToken(interviewId)
          : await getCandidateHRInterviewToken(interviewId);

        if (!isCurrentAttempt() || completionTransitionStartedRef.current) {
          return;
        }

        if (!tokenData?.token || !tokenData?.url) {
          throw new Error("Invalid LiveKit connection details.");
        }
        setInterviewInfo((previous) => ({
          ...previous,
          ...tokenData,
        }));
        interviewInfoRef.current = {
          ...interviewInfoRef.current,
          ...tokenData,
        };

        room = new Room({
          adaptiveStream: true,
          dynacast: true,
        });

        roomRef.current = room;

        room.on(RoomEvent.TrackSubscribed, () => {
          syncTracks(room);
        });

        room.on(RoomEvent.TrackUnsubscribed, () => {
          syncTracks(room);
        });

        room.on(RoomEvent.ParticipantConnected, () => {
          syncTracks(room);
          syncParticipantPresence(room);
          void refreshInterviewInfo();
        });

        room.on(RoomEvent.ParticipantDisconnected, () => {
          syncTracks(room);
          syncParticipantPresence(room);
          void refreshInterviewInfo();
        });

        room.on(RoomEvent.Reconnecting, () => {
          if (!isCurrentAttempt() || roomRef.current !== room) return;
          setConnectionStatus("Reconnecting");
        });

        room.on(RoomEvent.Reconnected, () => {
          if (!isCurrentAttempt() || roomRef.current !== room) return;
          setConnectionStatus("Connected");
          setRoomConnected(true);
          setError("");
          setTerminalDisconnectError(false);
          void refreshInterviewInfo();
        });

        room.on(RoomEvent.LocalTrackPublished, () => {
          syncTracks(room);
        });

        room.on(RoomEvent.LocalTrackUnpublished, () => {
          syncTracks(room);
        });

        // ===== START: PART 3 - LIVEKIT DISCONNECT HANDLING =====
        room.on(RoomEvent.Disconnected, (reason) => {
          if (!isCurrentAttempt() || roomRef.current !== room) return;

          setRoomConnected(false);
          setConnectionStatus("Disconnected");
          setConnecting(false);
          setLoading(false);
          setError(getDisconnectErrorMessage(reason));
          setTerminalDisconnectError(true);
          setMediaTracks([]);
          setOtherParticipantConnected(false);
          void refreshInterviewInfo();
        });
        // ===== END: PART 3 - LIVEKIT DISCONNECT HANDLING =====

        setConnecting(true);

        await room.connect(tokenData.url, tokenData.token);

        if (!isCurrentAttempt()) {
          if (roomRef.current === room) {
            await disconnectRoom(room);
          }
          return;
        }

        syncParticipantPresence(room);

        if (completionTransitionStartedRef.current) return;

        roomWasConnectedRef.current = true;
        setConnectionStatus("Connected");
        setRoomConnected(true);
        void refreshInterviewInfo();

        await room.localParticipant.setMicrophoneEnabled(true);

        if (!isCurrentAttempt() || completionTransitionStartedRef.current) {
          return;
        }

        await room.localParticipant.setCameraEnabled(true);

        if (!isCurrentAttempt() || completionTransitionStartedRef.current) {
          return;
        }

        setMicrophoneEnabled(room.localParticipant.isMicrophoneEnabled);

        setCameraEnabled(room.localParticipant.isCameraEnabled);

        syncTracks(room);
        setTerminalDisconnectError(false);
      } catch (err) {
        console.error("HR Interview connection failed:", err);

        if (isCurrentAttempt() && !completionTransitionStartedRef.current) {
          setConnectionStatus("Connection Failed");
          setError(
            err?.response?.data?.detail ||
              err?.response?.data?.message ||
              err?.message ||
              "Unable to connect to the HR interview.",
          );

          setRoomConnected(false);
        }

        if (room && roomRef.current === room) {
          await disconnectRoom(room);
        }
      } finally {
        if (isCurrentAttempt()) {
          setLoading(false);
          setConnecting(false);
          if (retryGeneration === retryGenerationRef.current) {
            retryInProgressRef.current = false;
          }
        }
      }
    };

    connectToRoom();

    return () => {
      active = false;
      if (connectionGenerationRef.current === generation) {
        connectionGenerationRef.current += 1;
      }
      void disconnectRoom();
    };
  }, [
    disconnectRoom,
    interviewInfoLoaded,
    interviewId,
    isCompany,
    connectionAttempt,
    refreshInterviewInfo,
    syncTracks,
    syncParticipantPresence,
  ]);

  const toggleMicrophone = async () => {
    const room = roomRef.current;

    if (!room || !roomConnected) return;

    try {
      const nextState = !microphoneEnabled;

      await room.localParticipant.setMicrophoneEnabled(nextState);

      setMicrophoneEnabled(nextState);
    } catch (err) {
      toast.error("Unable to change microphone settings.");
    }
  };

  const toggleCamera = async () => {
    const room = roomRef.current;

    if (!room || !roomConnected) return;

    try {
      const nextState = !cameraEnabled;

      await room.localParticipant.setCameraEnabled(nextState);

      setCameraEnabled(nextState);

      syncTracks(room);
    } catch (err) {
      toast.error("Unable to change camera settings.");
    }
  };

  const handleCompletionNavigation = () => {
    if (isCompany) {
      navigate("/company/hr-interviews", {
        state: { activeTab: "completed" },
      });
      return;
    }

    if (!interviewInfo?.application_id) {
      toast.error("Application details are unavailable. Please try again.");
      return;
    }

    navigate(`/candidate/applications/${interviewInfo.application_id}`, {
      state: { activeTab: "activity" },
    });
  };

  const leaveMeeting = () => {
    void disconnectRoom();
    setRoomConnected(false);
    if (isCompany) {
      const activeTab =
        interviewInfo?.status === "COMPLETED"
          ? "completed"
          : interviewInfo?.status === "CANCELLED"
            ? "cancelled"
            : interviewInfo?.status === "MISSED"
              ? "missed"
              : "scheduled";

      navigate("/company/hr-interviews", {
        state: {
          activeTab,
          ...(interviewInfo?.status === "COMPLETED"
            ? {
                successMessage:
                  "HR Interview completed and report submitted successfully.",
              }
            : {}),
        },
      });
      return;
    }

    navigate(-1);
  };

  const retryConnection = async () => {
    if (
      retryInProgressRef.current ||
      connecting ||
      completionTransitionStartedRef.current
    ) {
      return;
    }

    retryInProgressRef.current = true;
    const retryGeneration = ++retryGenerationRef.current;
    const retryConnectionGeneration = ++connectionGenerationRef.current;
    setError("");
    setRoomConnected(false);
    setConnecting(true);
    setConnectionStatus("Connecting");

    let disconnected = false;
    try {
      disconnected = await disconnectRoom();
    } catch (disconnectError) {
      console.error(
        "Failed to prepare HR interview room retry:",
        disconnectError,
      );
    }

    if (
      !isMountedRef.current ||
      retryGenerationRef.current !== retryGeneration ||
      connectionGenerationRef.current !== retryConnectionGeneration
    ) {
      return;
    }

    if (!disconnected) {
      if (retryGenerationRef.current === retryGeneration) {
        retryInProgressRef.current = false;
      }
      setLoading(false);
      setConnecting(false);
      setConnectionStatus("Connection Failed");
      setError(
        "The previous interview connection could not be closed. Please try again.",
      );
      return;
    }

    setMediaTracks([]);
    setOtherParticipantConnected(false);
    setConnectionAttempt((attempt) => attempt + 1);
  };

  const videoTracks = mediaTracks;
  const connectionIndicatorClass = completionConfirmed
    ? "bg-emerald-500"
    : connectionStatus === "Connected"
      ? "bg-green-500"
      : connectionStatus === "Reconnecting"
        ? "bg-amber-500"
        : connectionStatus === "Disconnected" ||
            connectionStatus === "Connection Failed"
          ? "bg-red-500"
          : "bg-yellow-500";

  return (
    <div className="flex min-h-screen flex-col bg-gray-950 text-white">
      {showCandidateNotifications ? (
        <CandidateDashboardHeader
          subtitle={`Interview ID: ${interviewId}`}
          rightAccessory={
            <div className="flex items-center gap-3">
              <span
                className={`h-2.5 w-2.5 rounded-full ${connectionIndicatorClass}`}
              />
              <span className="text-sm text-text-secondary">
                {completionConfirmed
                  ? "Completed"
                  : connectionStatus}
              </span>
            </div>
          }
        />
      ) : (
        <header className="flex items-center justify-between border-b border-white/10 px-6 py-4">
          <div>
            <h1 className="text-lg font-semibold">HireFlow HR Interview</h1>
            <p className="text-sm text-gray-400">
              Interview ID: {interviewId}
            </p>
          </div>

          <div className="flex items-center gap-3">
            <span
              className={`h-2.5 w-2.5 rounded-full ${connectionIndicatorClass}`}
            />
            <span className="text-sm text-gray-300">
              {completionConfirmed
                ? "Completed"
                : connectionStatus}
            </span>
          </div>
        </header>
      )}

      <main className="flex flex-1 flex-col items-center justify-center p-5">
        {completionConfirmed ? (
          <section
            role="status"
            className="w-full max-w-2xl rounded-2xl border border-emerald-500/30 bg-emerald-500/10 p-7 text-center shadow-xl sm:p-10"
          >
            <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-emerald-500/15 text-emerald-300">
              <CheckCircle2 size={30} />
            </div>
            <h2 className="mt-5 text-2xl font-bold text-white">
              {isCompany
                ? "Interview Completed Successfully"
                : "Your HR Interview is Completed"}
            </h2>
            <p className="mx-auto mt-3 max-w-xl text-sm leading-6 text-gray-300">
              {isCompany
                ? "The HR Interview report has been submitted successfully. The candidate can now view the submitted report."
                : "Your interview has been completed successfully. Your HR Interview report is now available."}
            </p>
            <button
              type="button"
              onClick={handleCompletionNavigation}
              disabled={!isCompany && !interviewInfo?.application_id}
              className="mt-7 rounded-lg bg-emerald-600 px-6 py-3 text-sm font-semibold text-white transition hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isCompany
                ? "Go to Completed Interviews"
                : "View Interview Report"}
            </button>
          </section>
        ) : (loading || connecting) && !terminalDisconnectError ? (
          <div className="text-center">
            <div className="mx-auto mb-4 h-10 w-10 animate-spin rounded-full border-4 border-white/20 border-t-white" />

            <p className="text-gray-300">Connecting to interview room...</p>
          </div>
        ) : error && !terminalDisconnectError ? (
          <div className="max-w-md rounded-xl border border-red-500/30 bg-red-500/10 p-6 text-center">
            <h2 className="mb-2 text-lg font-semibold text-red-400">
              Connection failed
            </h2>

            <p className="mb-5 text-sm text-gray-300">{error}</p>

            <div className="flex justify-center gap-3">
              <button
                onClick={retryConnection}
                className="rounded-lg bg-white px-4 py-2 text-sm font-medium text-gray-900"
              >
                Retry
              </button>

              <button
                onClick={leaveMeeting}
                className="rounded-lg border border-white/20 px-4 py-2 text-sm"
              >
                Go back
              </button>
            </div>
          </div>
        ) : (
          <div className="w-full max-w-6xl">
            {terminalDisconnectError && (
              <div
                role="alert"
                className="mb-5 rounded-xl border border-red-500/30 bg-red-500/10 p-5"
              >
                <h3 className="font-semibold text-red-400">
                  {connectionStatus === "Disconnected"
                    ? "Interview connection disconnected"
                    : "Interview connection recovery"}
                </h3>
                <p className="mt-2 text-sm text-gray-200">
                  {error ||
                    (connecting
                      ? "Retrying the interview connection..."
                      : "The interview connection has ended.")}
                </p>
                <button
                  type="button"
                  onClick={retryConnection}
                  disabled={connecting}
                  className="mt-4 rounded-lg bg-white px-4 py-2 text-sm font-medium text-gray-900 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {connecting ? "Retrying..." : "Retry"}
                </button>
              </div>
            )}

            {showDisconnectWaiting && (
              <div
                role="status"
                className="mb-5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-5"
              >
                <h3 className="text-base font-semibold text-amber-400">
                  Reconnection in progress
                </h3>
                <p className="mt-2 text-sm text-gray-300">
                  {disconnectView.countdown !== null
                    ? `Waiting for ${disconnectView.waitingForLabel} to reconnect: ${disconnectView.countdown}`
                    : interviewInfo?.disconnect_message ||
                      "Waiting for the other participant to reconnect."}
                </p>
              </div>
            )}

            {disconnectView.waitingForBackend &&
              !otherParticipantConnected && (
              <div
                role="status"
                className="mb-5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-5"
              >
                <p className="text-sm text-gray-200">
                  The 5-minute reconnect period has ended. Checking the latest
                  interview status...
                </p>
              </div>
            )}

            {disconnectView.showLeaveAction && (
              <div
                role="status"
                className="mb-5 rounded-xl border border-blue-500/30 bg-blue-500/10 p-5"
              >
                <p className="text-sm leading-6 text-gray-200">
                  {disconnectView.message}
                </p>
                <button
                  type="button"
                  onClick={leaveMeeting}
                  className="mt-4 rounded-lg bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-500"
                >
                  Leave room
                </button>
              </div>
            )}

            {noShowDeadline &&
              countdownNow !== null &&
              countdownNow < noShowDeadline &&
((isCompany && !candidateJoinedWithinGrace) ||
  (!isCompany &&
    candidateJoinedWithinGrace &&
    !companyJoinedWithinGrace))&& (
                <div className="mb-5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-5">
                  <h3 className="text-base font-semibold text-amber-400">
                    {isCompany ? "Waiting for Candidate" : "Waiting for HR"}
                  </h3>

                  <p className="mt-2 text-sm text-gray-300">
                    {isCompany
                      ? "The candidate has not joined the interview yet."
                      : "The HR representative has not joined the interview yet."}
                  </p>

                  <p className="mt-3 text-2xl font-bold tabular-nums text-white">
                    {formattedCountdown}
                  </p>

                  <p className="mt-1 text-xs text-gray-400">
                    Time remaining before the 5-minute grace period ends
                  </p>
                </div>
              )}

            {showCandidateNoShow && (
              <div className="mb-5 rounded-xl border border-red-500/30 bg-red-500/10 p-5">
                <h3 className="font-semibold text-red-400">
                  Candidate did not join
                </h3>
                <p className="mt-1 text-sm text-gray-300">
                  The 5-minute grace period has expired.
                </p>
              </div>
            )}

            {showCompanyNoShow && (
              <div className="mb-5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-5">
                <h3 className="font-semibold text-amber-400">
                  HR has not joined
                </h3>
                <p className="mt-1 text-sm text-gray-300">
                  The 5-minute grace period has expired. You can contact the
                  company.
                </p>

                {!contactEmailAlreadySent ? (
                  <button
                    type="button"
                    onClick={() => setShowContactModal(true)}
                    className="mt-4 rounded-lg bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-500"
                  >
                    Contact Company
                  </button>
                ) : (
                  <p className="mt-3 text-sm text-green-400">
                    Company has already been notified.
                  </p>
                )}
              </div>
            )}

            <div className="mb-5 flex items-center justify-between">
              <h2 className="text-lg font-medium">Live Interview</h2>

              <span className="text-sm text-gray-400">
                {videoTracks.length} video participant(s)
              </span>
            </div>

            {videoTracks.length > 0 ? (
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                {videoTracks.map((item) => (
                  <VideoTile key={item.id} mediaTrack={item} />
                ))}
              </div>
            ) : (
              <div className="flex min-h-[350px] items-center justify-center rounded-xl bg-gray-900">
                <p className="text-gray-400">Waiting for participants...</p>
              </div>
            )}

            {mediaTracks.map((item) => null)}

            {roomRef.current &&
              Array.from(roomRef.current.remoteParticipants.values()).map(
                (participant) =>
                  Array.from(participant.trackPublications.values())
                    .filter(
                      (publication) =>
                        publication.track?.kind === Track.Kind.Audio,
                    )
                    .map((publication) => (
                      <AudioOutput
                        key={publication.trackSid}
                        track={publication.track}
                      />
                    )),
              )}
          </div>
        )}
      </main>

      {showContactModal && !isCompany && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
          onClick={() => {
            if (!sendingContactEmail) setShowContactModal(false);
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="contact-company-title"
            className="w-full max-w-md rounded-2xl border border-white/10 bg-gray-900 p-6 shadow-2xl"
            onClick={(event) => event.stopPropagation()}
          >
            <h2
              id="contact-company-title"
              className="text-lg font-semibold text-white"
            >
              Contact Company
            </h2>

            <p className="mt-2 text-sm text-gray-300">
              Send an email notification to the company's registered email
              address about the HR no-show?
            </p>

            <div className="mt-4 rounded-lg bg-gray-800 p-3">
              <p className="text-xs text-gray-400">Company email</p>
              <p className="mt-1 break-all text-sm text-white">
                {interviewInfo?.company_email || "Company email is unavailable"}
              </p>
            </div>

            <div className="mt-6 flex justify-end gap-3">
              <button
                type="button"
                onClick={() => setShowContactModal(false)}
                disabled={sendingContactEmail}
                className="rounded-lg border border-white/20 px-4 py-2 text-sm font-medium text-gray-200 hover:bg-white/5 disabled:cursor-not-allowed disabled:opacity-50"
              >
                Cancel
              </button>

              <button
                type="button"
                onClick={handleContactCompany}
                disabled={
                  sendingContactEmail ||
                  contactEmailAlreadySent ||
                  !interviewInfo?.company_email
                }
                className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-500 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {sendingContactEmail ? "Sending..." : "Send Email"}
              </button>
            </div>
          </div>
        </div>
      )}

      {showReportModal && isCompany && (
        <HRInterviewReportModal
          interview={interviewInfo}
          onClose={() => setShowReportModal(false)}
          onSubmitted={handleReportSubmitted}
        />
      )}

      {!completionConfirmed && (
      <footer className="flex items-center justify-center gap-4 border-t border-white/10 px-5 py-5">
        <button
          onClick={toggleMicrophone}
          disabled={!roomConnected}
          className={`rounded-full px-5 py-3 text-sm font-medium disabled:opacity-40 ${
            microphoneEnabled
              ? "bg-gray-700 hover:bg-gray-600"
              : "bg-red-600 hover:bg-red-500"
          }`}
        >
          {microphoneEnabled ? "Mute microphone" : "Unmute microphone"}
        </button>

        {isCompany && (
          <>
          {/* ===== START: PART 3 - COMPLETE INTERVIEW DISABLED MESSAGE ===== */}
          <button
            type="button"
            onClick={() => setShowReportModal(true)}
            disabled={!canSubmitInterviewReport}
            title={
              canSubmitInterviewReport
                ? "Submit the HR interview report"
                : "Both attendees must be confirmed, and no disconnect may be active."
            }
            className="rounded-full bg-emerald-600 px-6 py-3 text-sm font-semibold text-white hover:bg-emerald-500 disabled:cursor-not-allowed disabled:bg-gray-700 disabled:text-gray-400"
          >
            Complete Interview
          </button>
          {/* ===== END: PART 3 - COMPLETE INTERVIEW DISABLED MESSAGE ===== */}
          </>
        )}

        <button
          onClick={toggleCamera}
          disabled={!roomConnected}
          className={`rounded-full px-5 py-3 text-sm font-medium disabled:opacity-40 ${
            cameraEnabled
              ? "bg-gray-700 hover:bg-gray-600"
              : "bg-red-600 hover:bg-red-500"
          }`}
        >
          {cameraEnabled ? "Turn camera off" : "Turn camera on"}
        </button>

        <button
          onClick={leaveMeeting}
          className="rounded-full bg-red-600 px-6 py-3 text-sm font-semibold hover:bg-red-500"
        >
          Leave interview
        </button>
      </footer>
      )}
    </div>
  );
}

export default HRInterviewRoom;

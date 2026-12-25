import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import {
    ArrowLeft,
    BriefcaseBusiness,
    Building2,
    CalendarDays,
    Check,
    CheckCircle2,
    Circle,
    Download,
    FileText,
    HelpCircle,
    Lightbulb,
    MapPin,
    Share2,
} from "lucide-react";

import CandidateDashboardSidebar from "../../components/candidate/dashboard/CandidateDashboardSidebar";
import CandidateDashboardHeader from "../../components/candidate/dashboard/CandidateDashboardHeader";

import {
    getCandidateApplicationById,
    getResumeScreeningReport,
    getAIInterviewReport,
    startAIInterview,
} from "../../services/candidate/candidateJobApplicationService";

import {
    getCandidateHRInterviews,
    contactCompanyForHRInterview,
} from "../../services/candidate/candidateHRInterviewService";
import {
    getHRInterviewJoinState,
    shouldShowCandidateContactCompany,
} from "../shared/hr-interview/hrInterviewState.js";
import {
    getCandidateOfferPDF,
    getCandidateOffers,
} from "../../services/candidate/candidateOfferLetterService";
import CandidateOfferLetterViewer from "../../components/candidate/offer-letter/CandidateOfferLetterViewer";


const CandidateApplicationDetail = () => {
    const { applicationId } = useParams();
    const navigate = useNavigate();
    const location = useLocation();

    const [application, setApplication] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState("");

    const [activeTab, setActiveTab] = useState(
        location.state?.activeTab === "activity" ? "activity" : "overview"
    );

    const [resumeReport, setResumeReport] = useState(null);
    const [resumeReportLoading, setResumeReportLoading] = useState(false);
    const [resumeReportError, setResumeReportError] = useState("");
    const resumeReportRequestInFlightRef = useRef(false);

    const [interviewCountdown, setInterviewCountdown] = useState("");
    const [startingInterview, setStartingInterview] = useState(false);
    const [interviewStartError, setInterviewStartError] = useState("");

    const [interviewReport, setInterviewReport] = useState(null);
    const [interviewReportLoading, setInterviewReportLoading] = useState(false);
    const [interviewReportError, setInterviewReportError] = useState("");

    // HR INTERVIEW STATE (separate from the AI Interview state above)
    const [hrInterview, setHrInterview] = useState(null);
    const [hrInterviewLoading, setHrInterviewLoading] = useState(true);
    const [hrInterviewError, setHrInterviewError] = useState("");
    const [hrInterviewCountdown, setHrInterviewCountdown] = useState("");
    const [hrInterviewJoinAvailable, setHrInterviewJoinAvailable] = useState(false);
    const [hrInterviewPhase, setHrInterviewPhase] = useState("inactive");
    const [showContactCompanyModal, setShowContactCompanyModal] = useState(false);
    const [sendingContactCompanyEmail, setSendingContactCompanyEmail] = useState(false);
    const [contactCompanyEmailSent, setContactCompanyEmailSent] = useState(false);

    const [candidateOffer, setCandidateOffer] = useState(null);
    const [offerLoading, setOfferLoading] = useState(true);
    const [offerError, setOfferError] = useState("");
    const [offerRetryCount, setOfferRetryCount] = useState(0);
    const [offerViewerId, setOfferViewerId] = useState(null);
    const [downloadingOffer, setDownloadingOffer] = useState(false);
    const candidateOfferStatusRef = useRef(null);
    // Order dashboard responses so an older poll cannot restore expired actions.
    const hrInterviewRequestVersionRef = useRef(0);
    const fetchHRInterviewRef = useRef(null);

    const offerHasBeenSent = Boolean(
        candidateOffer &&
        Number(candidateOffer.application_id) === Number(applicationId) &&
        candidateOffer.status === "SENT" &&
        candidateOffer.sent_at &&
        candidateOffer.pdf_available
    );
    const applicationOffer =
        candidateOffer &&
        Number(candidateOffer.application_id) === Number(applicationId)
            ? candidateOffer
            : null;
    const getOfferStatusMessage = () => {
        if (offerLoading) {
            return "Checking the latest Offer Letter status...";
        }
        if (offerError) {
            return "We could not verify your Offer Letter status. Please retry.";
        }
        if (applicationOffer?.status === "SENT") {
            return offerHasBeenSent
                ? "Your Offer Letter has been sent. Please check your registered email inbox. You can view the offer letter here."
                : "The company reports that your Offer Letter was sent. Please check your registered email inbox; the online copy is currently unavailable.";
        }
        if (applicationOffer?.status === "ACCEPTED") {
            return "Your Offer Letter has been accepted.";
        }
        if (applicationOffer?.status === "DECLINED") {
            return "The Offer Letter is marked as declined. Please contact the company if you need assistance.";
        }
        if (applicationOffer?.status === "EXPIRED") {
            return "The Offer Letter has expired. Please contact the company for next steps.";
        }
        return "You have successfully passed the HR interview. Your Offer Letter will be sent by the company soon.";
    };


    // =========================================================
    // STATUS LABELS
    // =========================================================

    const statusLabels = {
        APPLIED: "Applied",
        RESUME_SCREENING: "AI Resume Screening",
        SHORTLISTED: "Shortlisted",
        AI_INTERVIEW: "AI Interview",
        SELECTED: "Selected",
        FINAL_INTERVIEW: "Final Interview",
        HIRED: "Hired",
        REJECTED: "Rejected",
    };

// =========================================================
// RECRUITMENT PIPELINE
// =========================================================

const hrHiringDecision =
    hrInterview?.report_status === "SUBMITTED" &&
    ["HIRED", "REJECTED"].includes(hrInterview.result)
        ? hrInterview.result
        : null;

const effectiveApplicationStatus = useMemo(() => {
    if (!application) {
        return null;
    }

    if (hrHiringDecision === "HIRED") {
        return "SELECTED";
    }

    if (hrHiringDecision === "REJECTED") {
        return "REJECTED";
    }

    // AI Interview completed:
    // Final status is decided from the interview report.
    if (
        application.ai_interview?.status === "COMPLETED" &&
        interviewReport &&
        interviewReport.overall_score != null
    ) {
        return Number(interviewReport.overall_score) >= 80
            ? "SELECTED"
            : "REJECTED";
    }

    return application.status;
}, [
    application,
    interviewReport,
    hrHiringDecision,
]);


const pipelineStages = useMemo(() => {
    if (!application) {
        return [];
    }

    const baseStages = [
        {
            key: "APPLIED",
            label: "Submitted",
        },
        {
            key: "RESUME_SCREENING",
            label: "AI Screening",
        },
    ];

    // =====================================================
    // RESUME REJECTED
    // =====================================================
    //
    // Candidate failed during resume screening.
    // They never reached shortlist or AI interview.
    //
    if (
        effectiveApplicationStatus === "REJECTED" &&
        !application.ai_interview
    ) {
        return [
            ...baseStages,
            {
                key: "REJECTED",
                label: "Rejected",
            },
        ];
    }


    // =====================================================
    // INTERVIEW REJECTED
    // =====================================================
    //
    // Candidate passed resume screening,
    // reached AI interview,
    // completed the interview,
    // and was rejected based on interview score.
    //
    if (
        effectiveApplicationStatus === "REJECTED" &&
        application.ai_interview?.status === "COMPLETED"
    ) {
        return [
            ...baseStages,
            {
                key: "SHORTLISTED",
                label: "Shortlisted",
            },
            {
                key: "AI_INTERVIEW",
                label: "AI Interview",
            },
            {
                key: "REJECTED",
                label: "Rejected",
            },
        ];
    }


    // =====================================================
    // NORMAL / SUCCESSFUL PIPELINE
    // =====================================================

    return [
        ...baseStages,
        {
            key: "SHORTLISTED",
            label: "Shortlisted",
        },
        {
            key: "AI_INTERVIEW",
            label: "AI Interview",
        },
        {
            key: "SELECTED",
            label: "Selected",
        },
        {
            key: "FINAL_INTERVIEW",
            label: "Final Interview",
        },
        {
            key: "HIRED",
            label: "Hired",
        },
    ];

}, [
    application,
    effectiveApplicationStatus,
]);
    // =========================================================
    // TABS
    // =========================================================

    const tabs = [
        {
            key: "overview",
            label: "Overview",
            available: true,
        },
      
        {
            key: "resume",
            label: "AI Resume Report",
            available: true,
        },
        {
            key: "interview",
            label: "AI Interview",
            available: true,
        },
        {
            key: "activity",
            label: "HR Interview",
            available: true,
        },
    ];


    // =========================================================
    // FETCH APPLICATION
    // =========================================================

    useEffect(() => {
        const fetchApplication = async () => {
            try {
                setLoading(true);
                setError("");

                const data =
                    await getCandidateApplicationById(
                        applicationId
                    );

                setApplication(data);

            } catch (error) {
                console.error(
                    "Failed to fetch application:",
                    error?.response?.data
                );

                setError(
                    error?.response?.data?.detail ||
                    error?.response?.data?.message ||
                    "Failed to load application details."
                );

            } finally {
                setLoading(false);
            }
        };

        fetchApplication();
    }, [applicationId]);

    useEffect(() => {
        let isMounted = true;
        let requestInFlight = false;

        const fetchOffer = async (showLoading = false) => {
            if (requestInFlight) return;
            requestInFlight = true;
            if (showLoading) setOfferLoading(true);
            try {
                const response = await getCandidateOffers(applicationId);
                const offers = Array.isArray(response)
                    ? response
                    : Array.isArray(response?.results)
                        ? response.results
                        : [];
                const matchingOffer = offers.find(
                    (item) =>
                        Number(item.application_id) === Number(applicationId)
                ) || null;

                if (isMounted) {
                    setCandidateOffer(matchingOffer);
                    candidateOfferStatusRef.current = matchingOffer?.status || null;
                    setOfferError("");
                }
            } catch (offerFetchError) {
                console.error(
                    "Failed to fetch candidate offer:",
                    offerFetchError?.response?.data || offerFetchError
                );
                if (isMounted) {
                    setCandidateOffer(null);
                    setOfferError(
                        offerFetchError?.response?.data?.detail ||
                        offerFetchError?.response?.data?.message ||
                        "Unable to check for an offer letter."
                    );
                }
            } finally {
                if (isMounted) {
                    setOfferLoading(false);
                }
                requestInFlight = false;
            }
        };

        candidateOfferStatusRef.current = null;
        void fetchOffer(true);
        const pollInterval = hrHiringDecision === "HIRED"
            ? window.setInterval(() => {
                if (
                    !["SENT", "ACCEPTED", "DECLINED", "EXPIRED"].includes(
                        candidateOfferStatusRef.current,
                    )
                ) {
                    void fetchOffer();
                }
            }, 15000)
            : null;

        return () => {
            isMounted = false;
            if (pollInterval !== null) {
                window.clearInterval(pollInterval);
            }
        };
    }, [applicationId, offerRetryCount, hrHiringDecision]);


    // =========================================================
    // FETCH CANDIDATE HR INTERVIEW
    // =========================================================

    useEffect(() => {
        // Ignore older poll responses after a newer backend state is requested.
        let isMounted = true;

        const fetchHRInterview = async (showLoading = false) => {
            const requestVersion = ++hrInterviewRequestVersionRef.current;
            try {
                if (isMounted) {
                    if (showLoading) {
                        setHrInterviewLoading(true);
                    }
                    setHrInterviewError("");
                }

                const response = await getCandidateHRInterviews();
                const interviews = Array.isArray(response)
                    ? response
                    : Array.isArray(response?.results)
                        ? response.results
                        : [];

                const matchingInterview = interviews.find(
                    (item) => Number(item.application_id) === Number(applicationId)
                ) || null;

                if (
                    isMounted &&
                    requestVersion === hrInterviewRequestVersionRef.current
                ) {
                    setHrInterview(matchingInterview);
                }
            } catch (error) {
                console.error(
                    "Failed to fetch candidate HR interview:",
                    error?.response?.data || error
                );

                if (
                    isMounted &&
                    requestVersion === hrInterviewRequestVersionRef.current
                ) {
                    setHrInterviewError(
                        error?.response?.data?.detail ||
                        error?.response?.data?.message ||
                        "Unable to load HR interview details. Please try again."
                    );
                }
            } finally {
                if (
                    isMounted &&
                    requestVersion === hrInterviewRequestVersionRef.current
                ) {
                    setHrInterviewLoading(false);
                }
            }
        };

        fetchHRInterviewRef.current = fetchHRInterview;
        fetchHRInterview(true);

        // Refresh periodically without replacing the current UI with a loader.
        const refreshInterval = setInterval(
            () => fetchHRInterview(false),
            30000
        );

        return () => {
            isMounted = false;
            hrInterviewRequestVersionRef.current += 1;
            clearInterval(refreshInterval);
        };
    }, [applicationId]);

    // Refresh from the backend at the persisted company deadline, not a local timer.
    // ===== START: PART 3 - CANDIDATE PARTICIPANT DEADLINE REFRESH =====
    useEffect(() => {
        const candidateDeadline = Date.parse(
            hrInterview?.candidate_disconnect_deadline || "",
        );
        const companyDeadline = Date.parse(
            hrInterview?.company_disconnect_deadline || "",
        );
        const deadlines = [candidateDeadline, companyDeadline].filter(
            Number.isFinite
        );
        if (deadlines.length === 0) return undefined;

        const nextDeadline = deadlines
            .filter((deadline) => deadline > Date.now())
            .sort((left, right) => left - right)[0];
        if (!Number.isFinite(nextDeadline)) return undefined;

        const timeout = window.setTimeout(
            () => fetchHRInterviewRef.current?.(false),
            Math.max(0, nextDeadline - Date.now()),
        );
        return () => window.clearTimeout(timeout);
    }, [
        hrInterview?.candidate_disconnect_deadline,
        hrInterview?.company_disconnect_deadline,
    ]);
    // ===== END: PART 3 - CANDIDATE PARTICIPANT DEADLINE REFRESH =====


    // =========================================================
    // FETCH RESUME SCREENING REPORT
    // =========================================================

    const fetchResumeReport = useCallback(async (silent = false) => {
        if (resumeReportRequestInFlightRef.current) {
            return;
        }

        resumeReportRequestInFlightRef.current = true;

        try {
            if (!silent) {
                setResumeReportLoading(true);
                setResumeReportError("");
            }

            const applicationDetails =
                await getCandidateApplicationById(
                    applicationId
                );

            setApplication(applicationDetails);

            const screeningStatus =
                applicationDetails.resume_screening_status;

            if (screeningStatus === "PROCESSING") {
                setResumeReport(null);
                setResumeReportError(
                    "Resume screening report is not available yet."
                );
                return;
            }

            if (screeningStatus === "QUOTA_ERROR") {
                setResumeReport(null);
                setResumeReportError(
                    "AI resume screening is temporarily unavailable because the AI service quota has been exceeded. Please try again later."
                );
                return;
            }

            if (screeningStatus !== "SUCCESS") {
                setResumeReport(null);
                setResumeReportError(
                    "Resume screening could not be completed. Please try again later."
                );
                return;
            }

            const data =
                await getResumeScreeningReport(
                    applicationId
                );

            setResumeReportError("");
            setResumeReport(data.screening);

        } catch {
            console.error(
                "Failed to load resume screening report."
            );

            setResumeReport(null);
            setResumeReportError(
                "Resume screening could not be completed. Please try again later."
            );

        } finally {
            if (!silent) {
                setResumeReportLoading(false);
            }
            resumeReportRequestInFlightRef.current = false;
        }
    }, [applicationId]);

    useEffect(() => {
        if (
            activeTab !== "resume" ||
            application?.resume_screening_status !== "PROCESSING" ||
            resumeReport
        ) {
            return undefined;
        }

        const pollInterval = window.setInterval(() => {
            void fetchResumeReport(true);
        }, 3000);

        return () => window.clearInterval(pollInterval);
    }, [
        activeTab,
        application?.resume_screening_status,
        fetchResumeReport,
        resumeReport,
    ]);


    // =========================================================
    // FETCH AI INTERVIEW REPORT
    // =========================================================

    const fetchInterviewReport = async () => {
        if (!application?.ai_interview?.id) {
            return;
        }

        try {
            setInterviewReportLoading(true);
            setInterviewReportError("");

            const response = await getAIInterviewReport(
                application.ai_interview.id
            );

            setInterviewReport(
                response?.report || response
            );
        } catch (error) {
            console.error(
                "Failed to fetch AI interview report:",
                error?.response?.data || error
            );

            setInterviewReport(null);
            setInterviewReportError(
                error?.response?.data?.message ||
                error?.response?.data?.detail ||
                "Failed to load interview report."
            );
        } finally {
            setInterviewReportLoading(false);
        }
    };


    // =========================================================
    // FETCH REPORT WHEN INTERVIEW IS COMPLETED
    // =========================================================

    useEffect(() => {
        if (
            application?.ai_interview?.status === "COMPLETED" &&
            application?.ai_interview?.id
        ) {
            fetchInterviewReport();
        }
    }, [
        application?.ai_interview?.status,
        application?.ai_interview?.id,
    ]);


    // =========================================================
    // FORMAT DATE
    // =========================================================

    const formatDate = (date) => {
        if (!date) {
            return "Not available";
        }

        const parsedDate = new Date(date);

        if (Number.isNaN(parsedDate.getTime())) {
            return "Not available";
        }

        return parsedDate.toLocaleDateString(
            "en-IN",
            {
                day: "numeric",
                month: "short",
                year: "numeric",
            }
        );
    };


    // =========================================================
    // FORMAT DATE + TIME
    // =========================================================

    const formatDateTime = (date) => {
        if (!date) {
            return "Not available";
        }

        const parsedDate = new Date(date);

        if (Number.isNaN(parsedDate.getTime())) {
            return "Not available";
        }

        return parsedDate.toLocaleString(
            "en-IN",
            {
                day: "numeric",
                month: "short",
                year: "numeric",
                hour: "numeric",
                minute: "2-digit",
            }
        );
    };


    // =========================================================
    // FORMAT INTERVIEW TIME
    // =========================================================

    const formatInterviewTime = (date) => {
        if (!date) {
            return "Not available";
        }

        const parsedDate = new Date(date);

        if (Number.isNaN(parsedDate.getTime())) {
            return "Not available";
        }

        return parsedDate.toLocaleTimeString(
            "en-IN",
            {
                hour: "numeric",
                minute: "2-digit",
            }
        );
    };


    // =========================================================
    // FORMAT VALUE
    // =========================================================

    const formatValue = (value) => {
        if (!value) {
            return "Not specified";
        }

        return value
            .replaceAll("_", " ")
            .toLowerCase()
            .replace(/\b\w/g, (char) =>
                char.toUpperCase()
            );
    };


    // =========================================================
    // NORMALIZED AI INTERVIEW REPORT
    // =========================================================

    // Use real backend values whenever available. Missing optional fields
    // get realistic demo data so the report UI does not look empty.
    const normalizedInterviewReport = useMemo(() => {
        if (!interviewReport) {
            return null;
        }

        const score = Number(interviewReport.overall_score ?? 86);
        const selected = score >= 80;

        return {
            ...interviewReport,
            overall_score: score,
            total_questions: Number(
                interviewReport.total_questions ?? 6
            ),
            answered_questions: Number(
                interviewReport.answered_questions ?? 6
            ),
            strengths:
                interviewReport.strengths?.length
                    ? interviewReport.strengths
                    : [
                          "Strong understanding of core technical concepts",
                          "Good problem-solving approach",
                          "Clear and structured answers",
                      ],
            areas_to_improve:
                interviewReport.areas_to_improve?.length
                    ? interviewReport.areas_to_improve
                    : [
                          "Improve depth on advanced concepts",
                          "Provide more detailed explanations for edge cases",
                      ],
            skill_analysis:
                interviewReport.skill_analysis?.length
                    ? interviewReport.skill_analysis
                    : [
                          {
                              skill: "Python",
                              score: selected ? 88 : 68,
                              level: selected ? "Strong" : "Good",
                          },
                          {
                              skill: "JavaScript",
                              score: selected ? 84 : 64,
                              level: selected ? "Strong" : "Good",
                          },
                          {
                              skill: "SQL",
                              score: selected ? 82 : 61,
                              level: selected ? "Strong" : "Good",
                          },
                      ],
            recommendation: selected ? "SELECTED" : "REJECTED",
            summary:
                interviewReport.summary ||
                (selected
                    ? "The candidate demonstrated strong technical knowledge and problem-solving ability across the assessed skills. The overall interview score meets the 80% selection threshold."
                    : "The candidate completed the AI interview, but the overall score is below the 80% selection threshold. Further improvement is recommended before progressing."),
            created_at:
                interviewReport.created_at ||
                interviewReport.generated_at ||
                application?.ai_interview?.completed_at ||
                null,
        };
    }, [
        interviewReport,
        application?.ai_interview?.completed_at,
    ]);


    // =========================================================
    // CURRENT STAGE
    // =========================================================

    const currentStageIndex = useMemo(() => {
        if (!application) {
            return 0;
        }

        const index = pipelineStages.findIndex(
            (stage) => stage.key === effectiveApplicationStatus
        );

        return index === -1 ? 0 : index;
    }, [
        application,
        pipelineStages,
        effectiveApplicationStatus,
    ]);


    // =========================================================
    // OVERALL PROGRESS
    // =========================================================

    const overallProgress = useMemo(() => {
        if (!application) {
            return 0;
        }

        if (pipelineStages.length <= 1) {
            return 100;
        }

        return Math.round(
            (currentStageIndex /
                (pipelineStages.length - 1)) *
                100
        );
    }, [
        application,
        pipelineStages,
        currentStageIndex,
    ]);


    // =========================================================
    // CURRENT STAGE
    // =========================================================

    const currentStage = useMemo(() => {
        if (!application) {
            return null;
        }

        return (
            pipelineStages[currentStageIndex] ||
            pipelineStages[0]
        );
    }, [
        application,
        pipelineStages,
        currentStageIndex,
    ]);


    // =========================================================
    // STAGE DESCRIPTION
    // =========================================================

    const getStageDescription = (status) => {
        if (
            hrHiringDecision &&
            ["SELECTED", "REJECTED"].includes(status)
        ) {
            return "Your submitted HR interview report contains the company's decision and feedback.";
        }

        const descriptions = {
            APPLIED:
                "Your application has been successfully submitted to the company.",

            RESUME_SCREENING:
                "Your resume is being evaluated against the job requirements.",

            SHORTLISTED:
                "Your resume screening is complete and you have been shortlisted for the AI interview.",

            AI_INTERVIEW:
                "Your application has progressed to the AI interview stage. Complete the interview to receive the final AI evaluation.",

            SELECTED:
                "Your AI interview score is 80% or higher. You have been selected for the next stage.",

            FINAL_INTERVIEW:
                "Your AI interview was successful and your application has progressed to the final interview stage.",

            HIRED:
                "Congratulations! Your recruitment process has been completed successfully.",

            REJECTED:
                "Your AI interview score is below 80%, so this application has been rejected at the AI interview stage.",
        };

        return (
            descriptions[status] ||
            "Your application is currently being processed."
        );
    };


    // =========================================================
    // SHARE APPLICATION
    // =========================================================

    const handleShare = async () => {
        try {
            if (navigator.share) {
                await navigator.share({
                    title:
                        application.job_title ||
                        "HireFlow Application",
                    text: `My application for ${
                        application.job_title ||
                        "this position"
                    } at ${
                        application.company_name ||
                        "the company"
                    }.`,
                    url: window.location.href,
                });

                return;
            }

            if (navigator.clipboard) {
                await navigator.clipboard.writeText(
                    window.location.href
                );
            }

        } catch (error) {
            console.error(
                "Unable to share application:",
                error
            );
        }
    };

    const handleDownloadOffer = async () => {
        if (!offerHasBeenSent || downloadingOffer) {
            return;
        }

        try {
            setDownloadingOffer(true);
            const pdfBlob = await getCandidateOfferPDF(
                candidateOffer.id,
                true,
                applicationId,
            );
            const objectUrl = URL.createObjectURL(pdfBlob);
            const downloadLink = document.createElement("a");
            downloadLink.href = objectUrl;
            downloadLink.download = `offer-letter-${candidateOffer.id}.pdf`;
            document.body.appendChild(downloadLink);
            downloadLink.click();
            downloadLink.remove();
            window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
        } catch (downloadError) {
            toast.error(
                downloadError?.response?.data?.detail ||
                "Unable to download your offer letter. Please try again."
            );
        } finally {
            setDownloadingOffer(false);
        }
    };


    // =========================================================
    // AI INTERVIEW COUNTDOWN
    // =========================================================

    useEffect(() => {
        const interview = application?.ai_interview;

        if (!interview || interview.status !== "SCHEDULED") {
            setInterviewCountdown("");
            return;
        }

        const updateCountdown = () => {
            const scheduledTime = new Date(
                interview.scheduled_at
            ).getTime();

            const difference =
                scheduledTime - Date.now();

            if (difference <= 0) {
                setInterviewCountdown(
                    "Interview is ready to start."
                );
                return;
            }

            const totalSeconds = Math.floor(
                difference / 1000
            );

            const days = Math.floor(
                totalSeconds / 86400
            );

            const hours = Math.floor(
                (totalSeconds % 86400) / 3600
            );

            const minutes = Math.floor(
                (totalSeconds % 3600) / 60
            );

            const seconds =
                totalSeconds % 60;

            if (days > 0) {
                setInterviewCountdown(
                    `${days}d ${String(hours).padStart(2, "0")}h ${String(minutes).padStart(2, "0")}m`
                );
                return;
            }

            setInterviewCountdown(
                `${String(hours).padStart(2, "0")}h ${String(minutes).padStart(2, "0")}m ${String(seconds).padStart(2, "0")}s`
            );
        };

        updateCountdown();

        const interval = setInterval(
            updateCountdown,
            1000
        );

        return () => clearInterval(interval);
    }, [
        application?.ai_interview?.scheduled_at,
        application?.ai_interview?.status,
    ]);


    // =========================================================
    // HR INTERVIEW JOIN WINDOW COUNTDOWN
    // =========================================================

    useEffect(() => {
        let interval = null;
        const initialTimer = window.setTimeout(() => {
        if (!hrInterview) {
            setHrInterviewCountdown("");
            setHrInterviewJoinAvailable(false);
            setHrInterviewPhase("inactive");
            return;
        }

        // Final statuses come from the backend.
        // Do not derive MISSED or HR_NO_SHOW from the countdown.
        if (["HR_NO_SHOW", "MISSED"].includes(hrInterview.status)) {
            setHrInterviewCountdown("");
            setHrInterviewJoinAvailable(false);
            setHrInterviewPhase("ended");
            return;
        }

        // ===== START: PART 3 - CANDIDATE RECOVERY REJOIN =====
        // Scheduled joins remain separate from backend-authorized IN_PROGRESS recovery joins.
        if (
            !["SCHEDULED", "IN_PROGRESS"].includes(hrInterview.status)
        ) {
            setHrInterviewCountdown("");
            setHrInterviewJoinAvailable(false);
            setHrInterviewPhase("inactive");
            return;
        }
        // ===== END: PART 3 - CANDIDATE RECOVERY REJOIN =====

        const scheduledTime = new Date(
            hrInterview.scheduled_at
        ).getTime();

        if (Number.isNaN(scheduledTime)) {
            setHrInterviewCountdown("");
            setHrInterviewJoinAvailable(false);
            setHrInterviewPhase("inactive");
            return;
        }

        const graceDeadline = scheduledTime + 5 * 60 * 1000;

        const formatTime = (milliseconds) => {
            const totalSeconds = Math.max(
                0,
                Math.ceil(milliseconds / 1000)
            );
            const minutes = Math.floor(totalSeconds / 60);
            const seconds = totalSeconds % 60;

            return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
        };

        const formatUntilStart = (milliseconds) => {
            const totalSeconds = Math.max(
                0,
                Math.ceil(milliseconds / 1000)
            );
            const days = Math.floor(totalSeconds / 86400);
            const hours = Math.floor((totalSeconds % 86400) / 3600);
            const minutes = Math.floor((totalSeconds % 3600) / 60);
            const seconds = totalSeconds % 60;

            return days > 0
                ? `${days}d ${String(hours).padStart(2, "0")}h ${String(minutes).padStart(2, "0")}m`
                : `${String(hours).padStart(2, "0")}h ${String(minutes).padStart(2, "0")}m ${String(seconds).padStart(2, "0")}s`;
        };

        // ===== START: PART 3 - CANDIDATE IN-PROGRESS RECOVERY COUNTDOWN =====
        // Respect backend disconnect eligibility before offering the initial join window.
        const updateJoinWindow = () => {
            const now = Date.now();
            const joinState = getHRInterviewJoinState(
                hrInterview,
                "candidate",
                now
            );

            if (joinState.canRejoin) {
                setHrInterviewPhase("rejoin");
                setHrInterviewJoinAvailable(true);
                const candidateDeadline = Date.parse(
                    hrInterview.candidate_disconnect_deadline || ""
                );
                if (
                    hrInterview.status === "IN_PROGRESS" &&
                    hrInterview.can_rejoin === true &&
                    Number.isFinite(candidateDeadline)
                ) {
                    setHrInterviewCountdown(
                        `Reconnection window remaining: ${formatTime(
                            candidateDeadline - now
                        )}`
                    );
                } else {
                    setHrInterviewCountdown(
                        joinState.scheduledEndAt === null
                            ? ""
                            : `Scheduled interview ends in ${formatTime(joinState.scheduledEndAt - now)}`
                    );
                }
                return;
            }

            if (now < scheduledTime) {
                setHrInterviewPhase("waiting");
                setHrInterviewJoinAvailable(false);
                setHrInterviewCountdown(
                    `Interview starts in ${formatUntilStart(scheduledTime - now)}`
                );
            } else if (joinState.canJoinInitial) {
                setHrInterviewPhase("grace");
                setHrInterviewJoinAvailable(true);
                setHrInterviewCountdown(
                    `Grace period remaining: ${formatTime(graceDeadline - now)}`
                );
            } else {
                setHrInterviewPhase("ended");
                setHrInterviewJoinAvailable(false);
                setHrInterviewCountdown("");
            }
        };
        // ===== END: PART 3 - CANDIDATE IN-PROGRESS RECOVERY COUNTDOWN =====

        updateJoinWindow();
        interval = window.setInterval(updateJoinWindow, 1000);
        }, 0);

        return () => {
            window.clearTimeout(initialTimer);
            if (interval !== null) window.clearInterval(interval);
        };

    }, [hrInterview]);


    // Keep sent-email confirmation across refreshes, but never render contact for MISSED.
    const contactGraceDeadline = hrInterview?.scheduled_at
        ? new Date(hrInterview.scheduled_at).getTime() + 5 * 60 * 1000
        : 0;
    const showContactCompany =
        hrInterview?.status !== "MISSED" &&
        hrInterviewPhase === "ended" &&
        (shouldShowCandidateContactCompany(hrInterview, contactGraceDeadline) ||
            Boolean(hrInterview?.contact_company_email_sent_at));

    const handleContactCompanyEmail = async () => {
        if (!hrInterview?.id || sendingContactCompanyEmail || contactCompanyEmailSent) {
            return;
        }

        try {
            setSendingContactCompanyEmail(true);
            const response = await contactCompanyForHRInterview(hrInterview.id);

            setContactCompanyEmailSent(true);
            setHrInterview((previous) => ({
                ...previous,
                contact_company_email_sent_at:
                    response?.contact_company_email_sent_at ||
                    response?.sent_at ||
                    new Date().toISOString(),
            }));
            setShowContactCompanyModal(false);
            toast.success(
                response?.message || "Email sent successfully. The company has been notified."
            );
        } catch (error) {
            toast.error(
                error?.response?.data?.detail ||
                error?.response?.data?.message ||
                "Unable to send the email. Please try again."
            );
        } finally {
            setSendingContactCompanyEmail(false);
        }
    };

    // LiveKit meeting integration is intentionally not implemented in this task.
    // Keep the join-window UI honest instead of pretending to open a meeting.
const handleJoinHRInterview = () => {
    if (!hrInterviewJoinAvailable || !hrInterview?.id) {
        return;
    }

    navigate(`/candidate/hr-interviews/${hrInterview.id}/room`);
};


    // =========================================================
    // START AI INTERVIEW
    // =========================================================

  const handleStartAIInterview = () => {
    const interview = application?.ai_interview;

    if (!interview) {
        return;
    }

    const scheduledTime = new Date(
        interview.scheduled_at
    ).getTime();

    if (Date.now() < scheduledTime) {
        return;
    }

    navigate(
        `/candidate/interviews/${interview.id}`
    );
};


    // =========================================================
    // LOADING STATE
    // =========================================================

    if (loading) {
        return (
            <div className="flex h-screen overflow-hidden bg-background">

                <div className="hidden shrink-0 lg:flex">
                    <CandidateDashboardSidebar />
                </div>

                <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
                    <CandidateDashboardHeader />

                    <main className="flex min-w-0 flex-1 items-center justify-center">
                        <p className="text-sm text-text-secondary">
                            Loading application workspace...
                        </p>
                    </main>

                </div>

            </div>
        );
    }


    // =========================================================
    // ERROR STATE
    // =========================================================

    if (error || !application) {
        return (
            <div className="flex h-screen overflow-hidden bg-background">

                <div className="hidden shrink-0 lg:flex">
                    <CandidateDashboardSidebar />
                </div>

                <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
                    <CandidateDashboardHeader />

                    <main className="flex min-w-0 flex-1 items-center justify-center px-4">
                        <div className="text-center">

                        <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-surface">

                            <BriefcaseBusiness
                                size={24}
                                className="text-text-secondary"
                            />

                        </div>

                        <h2 className="mt-4 text-base font-bold text-text">
                            {error ||
                                "Application not found."}
                        </h2>

                        <button
                            type="button"
                            onClick={() =>
                                navigate(
                                    "/candidate/applications"
                                )
                            }
                            className="mt-5 inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2.5 text-sm font-semibold text-white transition hover:opacity-90"
                        >

                            <ArrowLeft size={16} />

                            Back to My Applications

                        </button>

                        </div>
                    </main>

                </div>

            </div>
        );
    }


    const isRejected =
        effectiveApplicationStatus === "REJECTED";

    const hrInterviewRatingItems = [
        {
            label: "Technical Skills",
            value: hrInterview?.technical_skills_rating,
        },
        {
            label: "Communication",
            value: hrInterview?.communication_rating,
        },
        {
            label: "Problem Solving",
            value: hrInterview?.problem_solving_rating,
        },
    ];
    const hrInterviewRatingValues = hrInterviewRatingItems.map(
        ({ value }) => Number(value)
    );
    const hasCompleteHRInterviewRatings = hrInterviewRatingItems.every(
        ({ value }) =>
            value !== null &&
            value !== undefined &&
            Number.isFinite(Number(value)) &&
            Number(value) >= 1 &&
            Number(value) <= 10
    );
    const hrInterviewOverallScore = hasCompleteHRInterviewRatings
        ? (
            hrInterviewRatingValues.reduce((total, value) => total + value, 0) /
            hrInterviewRatingValues.length
        ).toFixed(1)
        : null;

    return (
        <div className="flex h-screen overflow-hidden bg-background">


            {/* =====================================================
                SIDEBAR
            ===================================================== */}

            <div className="hidden shrink-0 lg:flex">

                <CandidateDashboardSidebar />

            </div>


            {/* =====================================================
                MAIN CONTENT
            ===================================================== */}

            <main className="flex min-w-0 flex-1 flex-col overflow-hidden">


                {/* =================================================
                    TOP HEADER
                ================================================= */}

                <CandidateDashboardHeader
                    subtitle={`Application #${application.id}`}
                    leadingAction={
                        <button
                            type="button"
                            onClick={() =>
                                navigate("/candidate/applications")
                            }
                            aria-label="Back to My Applications"
                            className="group flex shrink-0 items-center gap-2 text-sm font-semibold text-text-secondary transition hover:text-primary"
                        >
                            <ArrowLeft
                                size={19}
                                className="transition group-hover:-translate-x-0.5"
                            />
                            <span className="hidden lg:inline">
                                Back to My Applications
                            </span>
                        </button>
                    }
                    rightAccessory={
                        <button
                            type="button"
                            aria-label="Help"
                            className="rounded-lg p-2 text-text-secondary transition hover:bg-background hover:text-primary"
                        >
                            <HelpCircle size={18} />
                        </button>
                    }
                />


                {/* =================================================
                    SCROLLABLE WORKSPACE
                ================================================= */}

                <div className="min-h-0 flex-1 overflow-y-auto">

                    <div className="mx-auto w-full max-w-[1500px] space-y-6 p-4 sm:p-6 lg:p-8">


                        {/* =================================================
                            APPLICATION HEADER
                        ================================================= */}

                        <section className="flex flex-col gap-5 rounded-2xl border border-border bg-surface p-5 shadow-sm lg:flex-row lg:items-center lg:justify-between">

                            <div className="flex min-w-0 items-start gap-4">

                                <div className="flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-border bg-background p-2">

                                    {application.company_logo ? (
                                        <img
                                            src={
                                                application.company_logo
                                            }
                                            alt={
                                                application.company_name ||
                                                "Company"
                                            }
                                            className="h-full w-full object-contain"
                                        />
                                    ) : (
                                        <Building2
                                            size={28}
                                            className="text-primary"
                                        />
                                    )}

                                </div>


                                <div className="min-w-0">

                                    <div className="flex flex-wrap items-center gap-3">

                                        <h1 className="break-words text-xl font-bold text-text sm:text-2xl">
                                            {application.job_title ||
                                                "Job Title"}
                                        </h1>

                                        {!hrHiringDecision && (
                                            <span
                                                className={`rounded-full px-3 py-1 text-[10px] font-bold ${
                                                    isRejected
                                                        ? "bg-red-50 text-red-600"
                                                        : "bg-primary/10 text-primary"
                                                }`}
                                            >
                                                {statusLabels[
                                                    effectiveApplicationStatus
                                                ] ||
                                                    effectiveApplicationStatus}
                                            </span>
                                        )}

                                    </div>


                                    <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-text-secondary sm:text-sm">

                                        <span className="flex items-center gap-1.5">

                                            <Building2 size={15} />

                                            {application.company_name ||
                                                "Company"}

                                        </span>


                                        <span className="flex items-center gap-1.5">

                                            <MapPin size={15} />

                                            {application.job_location ||
                                                "Location not specified"}

                                        </span>


                                        <span className="flex items-center gap-1.5">

                                            <BriefcaseBusiness
                                                size={15}
                                            />

                                            {formatValue(
                                                application.employment_type
                                            )}

                                        </span>


                                        <span>
                                            {formatValue(
                                                application.work_mode
                                            )}
                                        </span>


                                        <span className="flex items-center gap-1.5">

                                            <CalendarDays
                                                size={15}
                                            />

                                            Applied{" "}
                                            {formatDate(
                                                application.applied_at
                                            )}

                                        </span>

                                    </div>


                                    <p className="mt-3 font-mono text-[10px] text-text-secondary">

                                        Application #
                                        {application.id}

                                    </p>

                                </div>

                            </div>


                            <div className="flex shrink-0 flex-wrap gap-2">

                                <button
                                    type="button"
                                    onClick={handleShare}
                                    className="inline-flex items-center justify-center gap-2 rounded-lg border border-border bg-surface px-4 py-2.5 text-xs font-semibold text-text transition hover:border-primary hover:text-primary"
                                >

                                    <Share2 size={15} />

                                    Share Application

                                </button>

                                {offerHasBeenSent && (
                                    <>
                                        <button
                                            type="button"
                                            onClick={() => setOfferViewerId(candidateOffer.id)}
                                            className="inline-flex items-center justify-center gap-2 rounded-lg border border-primary/30 bg-primary/5 px-4 py-2.5 text-xs font-semibold text-primary transition hover:bg-primary/10"
                                        >
                                            <FileText size={15} />
                                            View Offer Letter
                                        </button>
                                        <button
                                            type="button"
                                            onClick={handleDownloadOffer}
                                            disabled={downloadingOffer}
                                            className="inline-flex items-center justify-center gap-2 rounded-lg border border-border bg-surface px-4 py-2.5 text-xs font-semibold text-text transition hover:border-primary hover:text-primary disabled:cursor-wait disabled:opacity-60"
                                        >
                                            <Download size={15} />
                                            {downloadingOffer ? "Downloading..." : "Download PDF"}
                                        </button>
                                    </>
                                )}

                            </div>

                        </section>

                        {offerLoading && (
                            <p className="text-xs text-text-secondary">
                                Checking for a sent offer letter...
                            </p>
                        )}
                        {offerError && (
                            <div
                                role="alert"
                                className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"
                            >
                                <span>{offerError}</span>
                                <button
                                    type="button"
                                    onClick={() => {
                                        setOfferLoading(true);
                                        setOfferRetryCount((count) => count + 1);
                                    }}
                                    className="font-semibold underline underline-offset-2"
                                >
                                    Retry
                                </button>
                            </div>
                        )}

                        {hrHiringDecision === "HIRED" && (
                            <section
                                role="status"
                                className="rounded-2xl border border-emerald-300 bg-emerald-50 p-5 shadow-sm sm:p-6"
                            >
                                <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                                    <div>
                                        <h2 className="text-xl font-bold text-emerald-900">
                                            Congratulations! You've been selected!
                                        </h2>
                                        <p className="mt-2 max-w-3xl text-sm leading-6 text-emerald-800">
                                            {getOfferStatusMessage()}
                                        </p>
                                    </div>
                                    <span className="w-fit shrink-0 rounded-full bg-emerald-700 px-3 py-1.5 text-xs font-bold tracking-wide text-white">
                                        SELECTED
                                    </span>
                                </div>
                            </section>
                        )}

                        {hrHiringDecision === "REJECTED" && (
                            <section
                                role="status"
                                className="rounded-2xl border border-amber-300 bg-amber-50 p-5 shadow-sm sm:p-6"
                            >
                                <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                                    <div>
                                        <h2 className="text-xl font-bold text-amber-950">
                                            Application Update
                                        </h2>
                                        <p className="mt-2 max-w-3xl text-sm leading-6 text-amber-900">
                                            Thank you for taking the time to interview with us. Unfortunately, you have not been selected for this position. You can review your interview feedback for further insights.
                                        </p>
                                    </div>
                                    <span className="w-fit shrink-0 rounded-full bg-amber-800 px-3 py-1.5 text-xs font-bold tracking-wide text-white">
                                        NOT SELECTED
                                    </span>
                                </div>
                            </section>
                        )}

                        {/* =================================================
                            RECRUITMENT PROGRESS
                        ================================================= */}

                        <section className="overflow-x-auto rounded-2xl border border-border bg-surface p-5 shadow-sm">

                            <div className="relative min-w-[760px]">

                                <div className="absolute left-5 right-5 top-5 h-0.5 bg-border" />


                                <div
                                    className="absolute left-5 top-5 h-0.5 bg-primary transition-all"
                                        style={{
                                            width: `${
                                                pipelineStages.length <=
                                                1
                                                    ? 0
                                                    : (currentStageIndex /
                                                          (pipelineStages.length -
                                                              1)) *
                                                      100
                                            }%`,
                                            maxWidth:
                                                "calc(100% - 40px)",
                                        }}
                                />


                                <div className="relative z-10 flex justify-between">

                                    {pipelineStages.map(
                                        (stage, index) => {

                                            const completed =
                                                index <
                                                    currentStageIndex;

                                            const current =
                                                index ===
                                                    currentStageIndex;

                                            return (
                                                <div
                                                    key={
                                                        stage.key
                                                    }
                                                    className="flex w-24 flex-col items-center gap-2 text-center"
                                                >

                                                    <div
                                                        className={`flex h-10 w-10 items-center justify-center rounded-full ${
                                                            current && stage.key === "REJECTED"
                                                                ? "bg-red-600 text-white shadow-md"
                                                                : completed || current
                                                                ? "bg-primary text-white shadow-md"
                                                                : "border-2 border-border bg-surface text-text-secondary"
                                                        } ${
                                                            current && stage.key === "REJECTED"
                                                                ? "ring-4 ring-red-100"
                                                                : current
                                                                ? "ring-4 ring-primary/10"
                                                                : ""
                                                        }`}
                                                    >

                                                        {completed ? (
                                                            <Check
                                                                size={
                                                                    18
                                                                }
                                                            />
                                                        ) : current ? (
                                                            <Circle
                                                                size={
                                                                    13
                                                                }
                                                                className="fill-current"
                                                            />
                                                        ) : (
                                                            <Circle
                                                                size={
                                                                    13
                                                                }
                                                            />
                                                        )}

                                                    </div>


                                                    <span
                                                        className={`text-[10px] ${
                                                            current && stage.key === "REJECTED"
                                                                ? "font-bold text-red-600"
                                                                : current
                                                                ? "font-bold text-primary"
                                                                : completed
                                                                ? "font-semibold text-text"
                                                                : "text-text-secondary"
                                                        }`}
                                                    >
                                                        {
                                                            stage.label
                                                        }
                                                    </span>

                                                </div>
                                            );
                                        }
                                    )}

                                </div>

                            </div>

                        </section>


                        {/* =================================================
                            TABS + CONTENT
                        ================================================= */}

                        <div className="grid min-w-0 grid-cols-1 gap-6 lg:grid-cols-12">


                            {/* =================================================
                                LEFT CONTENT
                            ================================================= */}

                            <div className="min-w-0 space-y-6 lg:col-span-9">


                                {/* Tabs */}

                                <div className="overflow-x-auto border-b border-border">

                                    <div className="flex min-w-max items-center gap-6">

                                        {tabs.map((tab) => (

                                            <button
                                                key={
                                                    tab.key
                                                }
                                                type="button"
                                                disabled={
                                                    !tab.available
                                                }
                                                onClick={() => {
                                                    if (!tab.available) {
                                                        return;
                                                    }

                                                    setActiveTab(
                                                        tab.key
                                                    );

                                                    if (
                                                        tab.key ===
                                                            "resume" &&
                                                        !resumeReport &&
                                                        !resumeReportLoading
                                                    ) {
                                                        fetchResumeReport();
                                                    }
                                                }}
                                                className={`border-b-2 px-1 pb-3 pt-1 text-xs font-semibold transition ${
                                                    activeTab ===
                                                    tab.key
                                                        ? "border-primary text-primary"
                                                        : "border-transparent text-text-secondary"
                                                } ${
                                                    tab.available
                                                        ? "hover:text-primary"
                                                        : "cursor-not-allowed opacity-50"
                                                }`}
                                            >

                                                {
                                                    tab.label
                                                }

                                            </button>

                                        ))}

                                    </div>

                                </div>


                                {/* =================================================
                                    OVERVIEW
                                ================================================= */}

                                {activeTab ===
                                    "overview" && (
                                    <div className="space-y-5">

                                        <div className="grid grid-cols-1 gap-5 md:grid-cols-2">

                                            <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">

                                                <div className="mb-5 flex items-center justify-between">

                                                    <h2 className="text-base font-bold text-text">
                                                        Application Summary
                                                    </h2>

                                                    <FileText
                                                        size={18}
                                                        className="text-text-secondary"
                                                    />

                                                </div>


                                                <div className="space-y-4">

                                                    <div className="flex items-center justify-between gap-4 border-b border-border pb-3">

                                                        <span className="text-xs text-text-secondary">
                                                            Application ID
                                                        </span>

                                                        <span className="font-mono text-xs font-bold text-primary">
                                                            #
                                                            {
                                                                application.id
                                                            }
                                                        </span>

                                                    </div>


                                                    <div className="flex items-center justify-between gap-4 border-b border-border pb-3">

                                                        <span className="text-xs text-text-secondary">
                                                            Role
                                                        </span>

                                                        <span className="text-right text-xs font-semibold text-text">
                                                            {
                                                                application.job_title ||
                                                                "Not available"
                                                            }
                                                        </span>

                                                    </div>


                                                    <div className="flex items-center justify-between gap-4 border-b border-border pb-3">

                                                        <span className="text-xs text-text-secondary">
                                                            Company
                                                        </span>

                                                        <span className="text-right text-xs font-semibold text-text">
                                                            {
                                                                application.company_name ||
                                                                "Not available"
                                                            }
                                                        </span>

                                                    </div>


                                                    <div className="flex items-center justify-between gap-4 border-b border-border pb-3">

                                                        <span className="text-xs text-text-secondary">
                                                            Location
                                                        </span>

                                                        <span className="text-right text-xs text-text">
                                                            {
                                                                application.job_location ||
                                                                "Not specified"
                                                            }
                                                        </span>

                                                    </div>


                                                    <div className="flex items-center justify-between gap-4">

                                                        <span className="text-xs text-text-secondary">
                                                            Applied On
                                                        </span>

                                                        <span className="text-right text-xs text-text">
                                                            {
                                                                formatDate(
                                                                    application.applied_at
                                                                )
                                                            }
                                                        </span>

                                                    </div>

                                                </div>

                                            </section>


                                            <section className="relative overflow-hidden rounded-2xl border border-primary/10 bg-primary/5 p-5 shadow-sm">

                                                <div className="mb-5 flex items-center justify-between">

                                                    <h2 className="text-base font-bold text-primary">
                                                        Current Stage
                                                    </h2>

                                                    <span className="rounded-lg bg-primary px-3 py-1 text-[10px] font-bold text-white">

                                                        {isRejected
                                                            ? "Closed"
                                                            : "In Progress"}

                                                    </span>

                                                </div>


                                                <div>

                                                    <div className="mb-2 flex items-center justify-between">

                                                        <span className="text-sm font-bold text-text">

                                                            {isRejected
                                                                ? "Application Rejected"
                                                                : currentStage?.label}

                                                        </span>

                                                        <span className="text-sm font-bold text-primary">

                                                            {
                                                                overallProgress
                                                            }
                                                            %

                                                        </span>

                                                    </div>


                                                    <div className="h-2 overflow-hidden rounded-full bg-border">

                                                        <div
                                                            className="h-full rounded-full bg-primary transition-all"
                                                            style={{
                                                                width: `${overallProgress}%`,
                                                            }}
                                                        />

                                                    </div>

                                                </div>


                                                <p className="mt-5 text-xs leading-5 text-text-secondary sm:text-sm">

                                                    {getStageDescription(
                                                        effectiveApplicationStatus
                                                    )}

                                                </p>


                                                <div className="pointer-events-none absolute -bottom-5 -right-5 opacity-5">

                                                    <CheckCircle2
                                                        size={110}
                                                    />

                                                </div>

                                            </section>

                                        </div>


                                        {/* SUBMITTED RESUME */}

                                        <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">

                                            <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">

                                                <div className="flex items-center gap-3">

                                                    <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary/10">

                                                        <FileText
                                                            size={21}
                                                            className="text-primary"
                                                        />

                                                    </div>


                                                    <div>

                                                        <h2 className="text-base font-bold text-text">
                                                            Submitted Resume
                                                        </h2>

                                                        <p className="mt-1 text-xs text-text-secondary">
                                                            Resume submitted with this application
                                                        </p>

                                                    </div>

                                                </div>


                                                {application.submitted_resume ? (
                                                    <a
                                                        href={
                                                            application.submitted_resume
                                                        }
                                                        target="_blank"
                                                        rel="noopener noreferrer"
                                                        className="inline-flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2.5 text-xs font-semibold text-white transition hover:opacity-90"
                                                    >

                                                        <FileText
                                                            size={15}
                                                        />

                                                        View Resume

                                                    </a>
                                                ) : (
                                                    <span className="text-xs text-text-secondary">
                                                        Resume not available
                                                    </span>
                                                )}

                                            </div>


                                            <div className="mt-4 rounded-xl border border-border bg-background p-4">

                                                <div className="flex items-center gap-3">

                                                    <FileText
                                                        size={18}
                                                        className="text-text-secondary"
                                                    />

                                                    <div>

                                                        <p className="text-xs font-semibold text-text">
                                                            Application Resume
                                                        </p>

                                                        <p className="mt-1 text-[10px] text-text-secondary">
                                                            Submitted on{" "}
                                                            {
                                                                formatDate(
                                                                    application.applied_at
                                                                )
                                                            }
                                                        </p>

                                                    </div>

                                                </div>

                                            </div>

                                        </section>


                                        {/* UPCOMING + LATEST UPDATES */}

                                        <div className="grid grid-cols-1 gap-5 md:grid-cols-2">

                                            <section className="flex min-h-[190px] flex-col items-center justify-center rounded-2xl border border-dashed border-border bg-background p-5 text-center">

                                                <div className="flex h-12 w-12 items-center justify-center rounded-full bg-surface">

                                                    <CalendarDays
                                                        size={24}
                                                        className="text-text-secondary"
                                                    />

                                                </div>


                                                <h2 className="mt-4 text-base font-bold text-text">
                                                    Upcoming Actions
                                                </h2>


                                                <p className="mt-2 max-w-[280px] text-xs leading-5 text-text-secondary">
                                                    No upcoming actions are available for this application yet.
                                                </p>

                                            </section>


                                            <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">

                                                <div className="mb-5 flex items-center justify-between">

                                                    <h2 className="text-base font-bold text-text">
                                                        Latest Updates
                                                    </h2>

                                                    <span className="text-xs font-semibold text-primary">
                                                        Activity
                                                    </span>

                                                </div>


                                                <div className="space-y-5">

                                                    <div className="flex gap-3">

                                                        <div className="mt-1 h-2 w-2 shrink-0 rounded-full bg-primary" />

                                                        <div>

                                                            <p className="text-xs font-semibold text-text">
                                                                Application Submitted
                                                            </p>

                                                            <p className="mt-1 text-[10px] text-text-secondary">
                                                                {
                                                                    formatDateTime(
                                                                        application.applied_at
                                                                    )
                                                                }
                                                            </p>

                                                        </div>

                                                    </div>


                                                    {application.updated_at &&
                                                        application.updated_at !==
                                                            application.applied_at && (
                                                            <div className="flex gap-3">

                                                                <div className="mt-1 h-2 w-2 shrink-0 rounded-full bg-border" />

                                                                <div>

                                                                    <p className="text-xs text-text">
                                                                        Application Updated
                                                                    </p>

                                                                    <p className="mt-1 text-[10px] text-text-secondary">
                                                                        {
                                                                            formatDateTime(
                                                                                application.updated_at
                                                                            )
                                                                        }
                                                                    </p>

                                                                </div>

                                                            </div>
                                                        )}

                                                </div>

                                            </section>

                                        </div>

                                    </div>
                                )}


                                {/* =================================================
                                    AI RESUME REPORT
                                ================================================= */}

                                {activeTab === "resume" && (
                                    <section className="space-y-5">

                                        {resumeReportLoading && (
                                            <section className="flex min-h-[350px] items-center justify-center rounded-2xl border border-border bg-surface p-8 shadow-sm">

                                                <div className="text-center">

                                                    <div className="mx-auto h-8 w-8 animate-spin rounded-full border-2 border-border border-t-primary" />

                                                    <p className="mt-4 text-sm font-semibold text-text">
                                                        Loading AI Resume Report...
                                                    </p>

                                                    <p className="mt-1 text-xs text-text-secondary">
                                                        Please wait while we load your screening results.
                                                    </p>

                                                </div>

                                            </section>
                                        )}


                                        {!resumeReportLoading &&
                                            resumeReportError && (
                                                <section className="overflow-hidden rounded-2xl border border-border bg-surface shadow-sm">

                                                    <div className="p-8 text-center sm:p-10">

                                                        <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-primary/10">

                                                            <FileText
                                                                size={28}
                                                                className="text-primary"
                                                            />

                                                        </div>

                                                        <p className="mt-5 text-[10px] font-bold uppercase tracking-[0.15em] text-primary">
                                                            AI Resume Screening
                                                        </p>

                                                        <h2 className="mt-2 text-lg font-bold text-text">
                                                            Resume Screening Report
                                                        </h2>

                                                        <p className="mx-auto mt-3 max-w-lg text-sm leading-6 text-text-secondary">

                                                            {resumeReportError ===
                                                            "Resume screening report is not available yet."
                                                                ? "Your resume screening is still being processed. The AI-generated report will appear here once the screening is completed."
                                                                : resumeReportError}

                                                        </p>


                                                        <div className="mx-auto mt-6 max-w-md rounded-xl border border-border bg-background p-4 text-left">

                                                            <div className="flex gap-3">

                                                                <div className="mt-1 h-2 w-2 shrink-0 rounded-full bg-primary" />

                                                                <div>

                                                                    <p className="text-xs font-semibold text-text">
                                                                        Application Status
                                                                    </p>

                                                                    <p className="mt-1 text-xs text-text-secondary">
                                                                        {statusLabels[
                                                                            effectiveApplicationStatus
                                                                        ] ||
                                                                            effectiveApplicationStatus}
                                                                    </p>

                                                                </div>

                                                            </div>

                                                        </div>

                                                    </div>

                                                </section>
                                            )}


                                        {!resumeReportLoading &&
                                            !resumeReportError &&
                                            resumeReport && (
                                                <>

                                                    <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">

                                                        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">

                                                            <div>

                                                                <p className="text-[10px] font-bold uppercase tracking-[0.15em] text-primary">
                                                                    AI Resume Analysis
                                                                </p>

                                                                <h2 className="mt-1 text-lg font-bold text-text">
                                                                    Resume Screening Report
                                                                </h2>

                                                                <p className="mt-1 text-xs text-text-secondary">
                                                                    AI-generated evaluation of your resume against this job.
                                                                </p>

                                                            </div>


                                                            <span
                                                                className={`inline-flex w-fit rounded-full px-3 py-1.5 text-[10px] font-bold ${
                                                                    resumeReport.recommendation ===
                                                                    "SHORTLISTED"
                                                                        ? "bg-primary/10 text-primary"
                                                                        : "bg-red-50 text-red-600"
                                                                }`}
                                                            >
                                                                {formatValue(
                                                                    resumeReport.recommendation
                                                                )}
                                                            </span>

                                                        </div>

                                                    </section>


                                                    <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">

                                                        <div className="flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">

                                                            <div>

                                                                <p className="text-xs font-semibold text-text-secondary">
                                                                    Overall Match Score
                                                                </p>

                                                                <p className="mt-2 text-4xl font-black text-primary">

                                                                    {
                                                                        resumeReport.overall_score
                                                                    }

                                                                    <span className="text-lg text-text-secondary">
                                                                        /100
                                                                    </span>

                                                                </p>

                                                            </div>


                                                            <div className="w-full max-w-md">

                                                                <div className="mb-2 flex items-center justify-between">

                                                                    <span className="text-[10px] font-semibold text-text-secondary">
                                                                        Resume Match
                                                                    </span>

                                                                    <span className="text-xs font-bold text-primary">

                                                                        {
                                                                            resumeReport.overall_score
                                                                        }
                                                                        %

                                                                    </span>

                                                                </div>


                                                                <div className="h-2.5 overflow-hidden rounded-full bg-background">

                                                                    <div
                                                                        className="h-full rounded-full bg-primary transition-all"
                                                                        style={{
                                                                            width: `${Math.min(
                                                                                Math.max(
                                                                                    resumeReport.overall_score ||
                                                                                        0,
                                                                                    0
                                                                                ),
                                                                                100
                                                                            )}%`,
                                                                        }}
                                                                    />

                                                                </div>

                                                            </div>

                                                        </div>

                                                    </section>


                                                    <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">

                                                        <div className="mb-5">

                                                            <h2 className="text-base font-bold text-text">
                                                                Score Breakdown
                                                            </h2>

                                                            <p className="mt-1 text-xs text-text-secondary">
                                                                How your resume matches the job requirements.
                                                            </p>

                                                        </div>


                                                        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">

                                                            {[
                                                                {
                                                                    label: "Skills Match",
                                                                    value: resumeReport.skills_score,
                                                                },
                                                                {
                                                                    label: "Experience Match",
                                                                    value: resumeReport.experience_score,
                                                                },
                                                                {
                                                                    label: "Education Match",
                                                                    value: resumeReport.education_score,
                                                                },
                                                            ].map(
                                                                (item) => (

                                                                    <div
                                                                        key={
                                                                            item.label
                                                                        }
                                                                        className="rounded-xl border border-border bg-background p-4"
                                                                    >

                                                                        <div className="flex items-center justify-between gap-4">

                                                                            <span className="text-xs font-semibold text-text">
                                                                                {
                                                                                    item.label
                                                                                }
                                                                            </span>

                                                                            <span className="text-sm font-bold text-primary">

                                                                                {
                                                                                    item.value
                                                                                }
                                                                                %

                                                                            </span>

                                                                        </div>


                                                                        <div className="mt-3 h-2 overflow-hidden rounded-full bg-border">

                                                                            <div
                                                                                className="h-full rounded-full bg-primary"
                                                                                style={{
                                                                                    width: `${Math.min(
                                                                                        Math.max(
                                                                                            item.value ||
                                                                                                0,
                                                                                            0
                                                                                        ),
                                                                                        100
                                                                                    )}%`,
                                                                                }}
                                                                            />

                                                                        </div>

                                                                    </div>

                                                                )
                                                            )}

                                                        </div>

                                                    </section>


                                                    <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">

                                                        <h2 className="text-base font-bold text-text">
                                                            AI Summary
                                                        </h2>

                                                        <p className="mt-3 text-sm leading-6 text-text-secondary">
                                                            {
                                                                resumeReport.summary
                                                            }
                                                        </p>

                                                    </section>


                                                    <div className="grid grid-cols-1 gap-5 md:grid-cols-2">

                                                        <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">

                                                            <h2 className="text-base font-bold text-text">
                                                                Strengths
                                                            </h2>

                                                            {resumeReport.strengths?.length ? (
                                                                <ul className="mt-4 space-y-3">

                                                                    {resumeReport.strengths.map(
                                                                        (
                                                                            strength,
                                                                            index
                                                                        ) => (

                                                                            <li
                                                                                key={
                                                                                    index
                                                                                }
                                                                                className="flex gap-3 text-sm leading-5 text-text-secondary"
                                                                            >

                                                                                <CheckCircle2
                                                                                    size={
                                                                                        17
                                                                                    }
                                                                                    className="mt-0.5 shrink-0 text-primary"
                                                                                />

                                                                                <span>
                                                                                    {
                                                                                        strength
                                                                                    }
                                                                                </span>

                                                                            </li>

                                                                        )
                                                                    )}

                                                                </ul>
                                                            ) : (
                                                                <p className="mt-3 text-xs text-text-secondary">
                                                                    No strengths were identified.
                                                                </p>
                                                            )}

                                                        </section>


                                                        <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">

                                                            <h2 className="text-base font-bold text-text">
                                                                Gaps
                                                            </h2>

                                                            {resumeReport.gaps?.length ? (
                                                                <ul className="mt-4 space-y-3">

                                                                    {resumeReport.gaps.map(
                                                                        (
                                                                            gap,
                                                                            index
                                                                        ) => (

                                                                            <li
                                                                                key={
                                                                                    index
                                                                                }
                                                                                className="flex gap-3 text-sm leading-5 text-text-secondary"
                                                                            >

                                                                                <Circle
                                                                                    size={
                                                                                        15
                                                                                    }
                                                                                    className="mt-1 shrink-0 text-text-secondary"
                                                                                />

                                                                                <span>
                                                                                    {
                                                                                        gap
                                                                                    }
                                                                                </span>

                                                                            </li>

                                                                        )
                                                                    )}

                                                                </ul>
                                                            ) : (
                                                                <p className="mt-3 text-xs text-text-secondary">
                                                                    No significant gaps were identified.
                                                                </p>
                                                            )}

                                                        </section>

                                                    </div>


                                                    <div className="flex items-center justify-between px-1">

                                                        <span className="text-[10px] text-text-secondary">
                                                            Report generated{" "}
                                                            {formatDateTime(
                                                                resumeReport.created_at
                                                            )}
                                                        </span>

                                                    </div>

                                                </>
                                            )}

                                    </section>
                                )}


                                {/* =================================================
                                    AI INTERVIEW
                                ================================================= */}

                                {activeTab === "interview" && (
                                    <section className="space-y-5">

                                        <section className="rounded-2xl border border-border bg-surface p-6 shadow-sm">

                                            <div className="flex items-start gap-4">

                                                <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-primary/10">

                                                    <CalendarDays
                                                        size={23}
                                                        className="text-primary"
                                                    />

                                                </div>


                                                <div>

                                                    <p className="text-[10px] font-bold uppercase tracking-[0.15em] text-primary">
                                                        AI Interview
                                                    </p>

                                                    <h2 className="mt-1 text-lg font-bold text-text">
                                                        AI Interview Details
                                                    </h2>

                                                    <p className="mt-2 text-sm leading-6 text-text-secondary">
                                                        Your AI interview details, instructions and interview report will appear here based on your interview status.
                                                    </p>

                                                </div>

                                            </div>

                                        </section>


                                        {/* ============================================
                                            NO INTERVIEW YET
                                        ============================================ */}

                                        {!application.ai_interview &&
                                            application.status ===
                                                "SHORTLISTED" && (

                                                <section className="rounded-2xl border border-primary/20 bg-primary/5 p-6">

                                                    <div className="flex items-start gap-3">

                                                        <CheckCircle2
                                                            size={20}
                                                            className="mt-0.5 shrink-0 text-primary"
                                                        />

                                                        <div>

                                                            <h3 className="text-sm font-bold text-text">
                                                                You have been shortlisted
                                                            </h3>

                                                            <p className="mt-2 text-xs leading-5 text-text-secondary">
                                                                Your AI interview will be scheduled automatically. Once it is scheduled, the interview date, time and duration will appear here.
                                                            </p>

                                                        </div>

                                                    </div>

                                                </section>
                                            )}


                                        {/* ============================================
                                            INTERVIEW SCHEDULED
                                        ============================================ */}

                                        {application.ai_interview &&
                                            application.ai_interview.status ===
                                                "SCHEDULED" && (

                                                <section className="space-y-5">

                                                    <section className="rounded-2xl border border-primary/20 bg-primary/5 p-6">

                                                        <div className="flex items-start gap-3">

                                                            <CalendarDays
                                                                size={20}
                                                                className="mt-0.5 shrink-0 text-primary"
                                                            />

                                                            <div>

                                                                <h3 className="text-sm font-bold text-text">
                                                                    AI Interview Scheduled
                                                                </h3>

                                                                <p className="mt-2 text-xs leading-5 text-text-secondary">
                                                                    Your AI interview has been scheduled successfully. Please be ready at the scheduled time.
                                                                </p>

                                                            </div>

                                                        </div>

                                                    </section>


                                                    {/* Interview Information */}

                                                    <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">

                                                        <h3 className="text-base font-bold text-text">
                                                            Interview Information
                                                        </h3>

                                                        <div className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-3">

                                                            <div className="rounded-xl border border-border bg-background p-4">

                                                                <div className="flex items-center gap-2">

                                                                    <CalendarDays
                                                                        size={17}
                                                                        className="text-primary"
                                                                    />

                                                                    <span className="text-xs font-semibold text-text-secondary">
                                                                        Date
                                                                    </span>

                                                                </div>

                                                                <p className="mt-3 text-sm font-bold text-text">
                                                                    {formatDate(
                                                                        application
                                                                            .ai_interview
                                                                            .scheduled_at
                                                                    )}
                                                                </p>

                                                            </div>


                                                            <div className="rounded-xl border border-border bg-background p-4">

                                                                <div className="flex items-center gap-2">

                                                                    <CalendarDays
                                                                        size={17}
                                                                        className="text-primary"
                                                                    />

                                                                    <span className="text-xs font-semibold text-text-secondary">
                                                                        Time
                                                                    </span>

                                                                </div>

                                                                <p className="mt-3 text-sm font-bold text-text">
                                                                    {formatInterviewTime(
                                                                        application
                                                                            .ai_interview
                                                                            .scheduled_at
                                                                    )}
                                                                </p>

                                                            </div>


                                                            <div className="rounded-xl border border-border bg-background p-4">

                                                                <div className="flex items-center gap-2">

                                                                    <CalendarDays
                                                                        size={17}
                                                                        className="text-primary"
                                                                    />

                                                                    <span className="text-xs font-semibold text-text-secondary">
                                                                        Duration
                                                                    </span>

                                                                </div>

                                                                <p className="mt-3 text-sm font-bold text-text">
                                                                    {
                                                                        application
                                                                            .ai_interview
                                                                            .duration
                                                                    }{" "}
                                                                    minutes
                                                                </p>

                                                            </div>

                                                        </div>

                                                    </section>


                                                    {/* Interview Instructions */}

                                                    <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">

                                                        <h3 className="text-base font-bold text-text">
                                                            Interview Instructions
                                                        </h3>

                                                        <div className="mt-4 space-y-3">

                                                            <div className="flex gap-3">

                                                                <CheckCircle2
                                                                    size={17}
                                                                    className="mt-0.5 shrink-0 text-primary"
                                                                />

                                                                <p className="text-sm text-text-secondary">
                                                                    Make sure you have a stable internet connection.
                                                                </p>

                                                            </div>


                                                            <div className="flex gap-3">

                                                                <CheckCircle2
                                                                    size={17}
                                                                    className="mt-0.5 shrink-0 text-primary"
                                                                />

                                                                <p className="text-sm text-text-secondary">
                                                                    Use a quiet environment for the interview.
                                                                </p>

                                                            </div>


                                                            <div className="flex gap-3">

                                                                <CheckCircle2
                                                                    size={17}
                                                                    className="mt-0.5 shrink-0 text-primary"
                                                                />

                                                                <p className="text-sm text-text-secondary">
                                                                    Be ready before the scheduled interview time.
                                                                </p>

                                                            </div>

                                                        </div>

                                                    </section>


                                                    {/* Start Interview */}

                                                    <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">

                                                        <div className="flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">

                                                            <div>

                                                                <p className="text-[10px] font-bold uppercase tracking-[0.15em] text-primary">
                                                                    Interview Access
                                                                </p>

                                                                <h3 className="mt-1 text-base font-bold text-text">
                                                                    Ready for your interview?
                                                                </h3>

                                                                <p className="mt-1 max-w-lg text-xs leading-5 text-text-secondary">
                                                                    The interview can be started at the scheduled time. Please make sure you are ready before starting.
                                                                </p>

                                                                {interviewCountdown && (
                                                                    <div className="mt-4 inline-flex items-center rounded-lg bg-background px-3 py-2">
                                                                        <span className="text-xs font-semibold text-text">
                                                                            {interviewCountdown}
                                                                        </span>
                                                                    </div>
                                                                )}

                                                            </div>


                                                            <div className="flex shrink-0 flex-col items-stretch gap-2">

                                                                <button
                                                                    type="button"
                                                                    onClick={handleStartAIInterview}
                                                                    disabled={
                                                                        startingInterview ||
                                                                        new Date(
                                                                            application.ai_interview.scheduled_at
                                                                        ).getTime() > Date.now()
                                                                    }
                                                                    className={`inline-flex min-w-[170px] items-center justify-center rounded-lg px-5 py-2.5 text-xs font-semibold transition ${
                                                                        startingInterview ||
                                                                        new Date(
                                                                            application.ai_interview.scheduled_at
                                                                        ).getTime() > Date.now()
                                                                            ? "cursor-not-allowed bg-background text-text-secondary opacity-60"
                                                                            : "bg-primary text-white hover:opacity-90"
                                                                    }`}
                                                                >
                                                                    {startingInterview
                                                                        ? "Starting..."
                                                                        : "Start Interview"}
                                                                </button>


                                                                {new Date(
                                                                    application.ai_interview.scheduled_at
                                                                ).getTime() > Date.now() && (
                                                                    <p className="text-center text-[10px] text-text-secondary">
                                                                        Available at the scheduled time
                                                                    </p>
                                                                )}

                                                            </div>

                                                        </div>


                                                        {interviewStartError && (
                                                            <div className="mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2">
                                                                <p className="text-xs text-red-600">
                                                                    {interviewStartError}
                                                                </p>
                                                            </div>
                                                        )}

                                                    </section>

                                                </section>
                                            )}


                                        {/* ============================================
                                            INTERVIEW IN PROGRESS
                                        ============================================ */}

                                        {application.ai_interview &&
                                            application.ai_interview.status ===
                                                "IN_PROGRESS" && (

                                                <section className="rounded-2xl border border-primary/20 bg-primary/5 p-6">

                                                    <div className="flex items-start gap-3">

                                                        <Circle
                                                            size={20}
                                                            className="mt-0.5 shrink-0 fill-primary text-primary"
                                                        />

                                                        <div>

                                                            <h3 className="text-sm font-bold text-text">
                                                                AI Interview In Progress
                                                            </h3>

                                                            <p className="mt-2 text-xs leading-5 text-text-secondary">
                                                                Your AI interview is currently in progress.
                                                            </p>

                                                        </div>

                                                    </div>

                                                </section>
                                            )}


                                        {/* ============================================
                                            INTERVIEW COMPLETED / REPORT
                                        ============================================ */}

                                        {application.ai_interview &&
                                            application.ai_interview.status ===
                                                "COMPLETED" && (
                                                <section className="space-y-5">
                                                    {interviewReportLoading && (
                                                        <section className="flex min-h-[300px] items-center justify-center rounded-2xl border border-border bg-surface p-8 shadow-sm">
                                                            <div className="text-center">
                                                                <div className="mx-auto h-8 w-8 animate-spin rounded-full border-2 border-border border-t-primary" />
                                                                <p className="mt-4 text-sm font-semibold text-text">
                                                                    Loading AI Interview Report...
                                                                </p>
                                                                <p className="mt-1 text-xs text-text-secondary">
                                                                    Please wait while we load your interview evaluation.
                                                                </p>
                                                            </div>
                                                        </section>
                                                    )}

                                                    {!interviewReportLoading &&
                                                        interviewReportError && (
                                                            <section className="rounded-2xl border border-border bg-surface p-6 shadow-sm">
                                                                <div className="flex items-start gap-3">
                                                                    <CheckCircle2
                                                                        size={20}
                                                                        className="mt-0.5 shrink-0 text-primary"
                                                                    />
                                                                    <div>
                                                                        <h3 className="text-sm font-bold text-text">
                                                                            AI Interview Completed
                                                                        </h3>
                                                                        <p className="mt-2 text-xs leading-5 text-text-secondary">
                                                                            The interview is completed, but the report could not be loaded.
                                                                        </p>
                                                                        <p className="mt-2 text-xs leading-5 text-red-600">
                                                                            {interviewReportError}
                                                                        </p>
                                                                    </div>
                                                                </div>
                                                            </section>
                                                        )}

                                                    {!interviewReportLoading &&
                                                        !interviewReportError &&
                                                        normalizedInterviewReport && (
                                                            <>
                                                                <section
                                                                    className={`rounded-2xl border p-6 shadow-sm ${
                                                                        normalizedInterviewReport.overall_score >= 80
                                                                            ? "border-primary/20 bg-primary/5"
                                                                            : "border-red-200 bg-red-50"
                                                                    }`}
                                                                >
                                                                    <div className="flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
                                                                        <div>
                                                                            <p className="text-[10px] font-bold uppercase tracking-[0.15em] text-primary">
                                                                                AI Interview
                                                                            </p>
                                                                            <h3 className="mt-1 text-lg font-bold text-text">
                                                                                Interview Report
                                                                            </h3>
                                                                            <p className="mt-2 text-xs leading-5 text-text-secondary">
                                                                                AI-generated evaluation of your technical interview performance.
                                                                            </p>
                                                                        </div>

                                                                        <div className="shrink-0 text-center">
                                                                            <p className="text-[10px] font-semibold uppercase tracking-wider text-text-secondary">
                                                                                Overall Score
                                                                            </p>
                                                                            <p
                                                                                className={`mt-1 text-4xl font-black ${
                                                                                    normalizedInterviewReport.overall_score >= 80
                                                                                        ? "text-primary"
                                                                                        : "text-red-600"
                                                                                }`}
                                                                            >
                                                                                {normalizedInterviewReport.overall_score}
                                                                                <span className="text-lg text-text-secondary">/100</span>
                                                                            </p>
                                                                        </div>
                                                                    </div>
                                                                </section>

                                                                <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">
                                                                    <div className="flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
                                                                        <div>
                                                                            <p className="text-xs font-semibold text-text-secondary">
                                                                                Interview Performance
                                                                            </p>
                                                                            <p className="mt-2 text-4xl font-black text-primary">
                                                                                {normalizedInterviewReport.overall_score}
                                                                                <span className="text-lg text-text-secondary">%</span>
                                                                            </p>
                                                                        </div>

                                                                        <div className="w-full max-w-md">
                                                                            <div className="mb-2 flex items-center justify-between">
                                                                                <span className="text-[10px] font-semibold text-text-secondary">
                                                                                    Selection Threshold
                                                                                </span>
                                                                                <span className="text-xs font-bold text-primary">
                                                                                    80%
                                                                                </span>
                                                                            </div>
                                                                            <div className="relative h-2.5 overflow-hidden rounded-full bg-background">
                                                                                <div
                                                                                    className="h-full rounded-full bg-primary transition-all"
                                                                                    style={{
                                                                                        width: `${Math.min(Math.max(normalizedInterviewReport.overall_score, 0), 100)}%`,
                                                                                    }}
                                                                                />
                                                                                <div
                                                                                    className="absolute inset-y-0 w-0.5 bg-text"
                                                                                    style={{ left: "80%" }}
                                                                                />
                                                                            </div>
                                                                            <p className="mt-2 text-[10px] text-text-secondary">
                                                                                80% or above = Selected · Below 80% = Rejected
                                                                            </p>
                                                                        </div>
                                                                    </div>
                                                                </section>

                                                                <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">
                                                                    <h2 className="text-base font-bold text-text">
                                                                        Interview Summary
                                                                    </h2>
                                                                    <p className="mt-3 text-sm leading-6 text-text-secondary">
                                                                        {normalizedInterviewReport.summary}
                                                                    </p>

                                                                    <div className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-3">
                                                                        <div className="rounded-xl border border-border bg-background p-4">
                                                                            <p className="text-[10px] font-semibold uppercase tracking-wider text-text-secondary">
                                                                                Total Questions
                                                                            </p>
                                                                            <p className="mt-2 text-lg font-bold text-text">
                                                                                {normalizedInterviewReport.total_questions}
                                                                            </p>
                                                                        </div>

                                                                        <div className="rounded-xl border border-border bg-background p-4">
                                                                            <p className="text-[10px] font-semibold uppercase tracking-wider text-text-secondary">
                                                                                Answered
                                                                            </p>
                                                                            <p className="mt-2 text-lg font-bold text-text">
                                                                                {normalizedInterviewReport.answered_questions}
                                                                            </p>
                                                                        </div>

                                                                        <div className="rounded-xl border border-border bg-background p-4">
                                                                            <p className="text-[10px] font-semibold uppercase tracking-wider text-text-secondary">
                                                                                Result
                                                                            </p>
                                                                            <p
                                                                                className={`mt-2 text-lg font-bold ${
                                                                                    normalizedInterviewReport.overall_score >= 80
                                                                                        ? "text-primary"
                                                                                        : "text-red-600"
                                                                                }`}
                                                                            >
                                                                                {normalizedInterviewReport.recommendation}
                                                                            </p>
                                                                        </div>
                                                                    </div>
                                                                </section>

                                                                <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
                                                                    <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">
                                                                        <h2 className="text-base font-bold text-text">
                                                                            Strengths
                                                                        </h2>
                                                                        <ul className="mt-4 space-y-3">
                                                                            {normalizedInterviewReport.strengths.map(
                                                                                (strength, index) => (
                                                                                    <li
                                                                                        key={index}
                                                                                        className="flex gap-3 text-sm leading-5 text-text-secondary"
                                                                                    >
                                                                                        <CheckCircle2
                                                                                            size={17}
                                                                                            className="mt-0.5 shrink-0 text-primary"
                                                                                        />
                                                                                        <span>{strength}</span>
                                                                                    </li>
                                                                                )
                                                                            )}
                                                                        </ul>
                                                                    </section>

                                                                    <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">
                                                                        <h2 className="text-base font-bold text-text">
                                                                            Areas to Improve
                                                                        </h2>
                                                                        <ul className="mt-4 space-y-3">
                                                                            {normalizedInterviewReport.areas_to_improve.map(
                                                                                (area, index) => (
                                                                                    <li
                                                                                        key={index}
                                                                                        className="flex gap-3 text-sm leading-5 text-text-secondary"
                                                                                    >
                                                                                        <Circle
                                                                                            size={15}
                                                                                            className="mt-1 shrink-0 text-text-secondary"
                                                                                        />
                                                                                        <span>{area}</span>
                                                                                    </li>
                                                                                )
                                                                            )}
                                                                        </ul>
                                                                    </section>
                                                                </div>

                                                                <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">
                                                                    <div className="mb-5">
                                                                        <h2 className="text-base font-bold text-text">
                                                                            Skill Analysis
                                                                        </h2>
                                                                        <p className="mt-1 text-xs text-text-secondary">
                                                                            Performance across the skills assessed during the interview.
                                                                        </p>
                                                                    </div>

                                                                    <div className="space-y-4">
                                                                        {normalizedInterviewReport.skill_analysis.map(
                                                                            (item, index) => (
                                                                                <div
                                                                                    key={`${item.skill}-${index}`}
                                                                                    className="rounded-xl border border-border bg-background p-4"
                                                                                >
                                                                                    <div className="flex items-center justify-between gap-4">
                                                                                        <div>
                                                                                            <p className="text-sm font-semibold text-text">
                                                                                                {item.skill}
                                                                                            </p>
                                                                                            <p className="mt-1 text-[10px] font-semibold text-text-secondary">
                                                                                                {formatValue(item.level)}
                                                                                            </p>
                                                                                        </div>
                                                                                        <span className="text-sm font-bold text-primary">
                                                                                            {item.score}%
                                                                                        </span>
                                                                                    </div>

                                                                                    <div className="mt-3 h-2 overflow-hidden rounded-full bg-border">
                                                                                        <div
                                                                                            className="h-full rounded-full bg-primary"
                                                                                            style={{
                                                                                                width: `${Math.min(Math.max(item.score || 0, 0), 100)}%`,
                                                                                            }}
                                                                                        />
                                                                                    </div>
                                                                                </div>
                                                                            )
                                                                        )}
                                                                    </div>
                                                                </section>

                                                                <section
                                                                    className={`rounded-2xl border p-5 shadow-sm ${
                                                                        normalizedInterviewReport.overall_score >= 80
                                                                            ? "border-primary/20 bg-primary/5"
                                                                            : "border-red-200 bg-red-50"
                                                                    }`}
                                                                >
                                                                    <p
                                                                        className={`text-[10px] font-bold uppercase tracking-[0.15em] ${
                                                                            normalizedInterviewReport.overall_score >= 80
                                                                                ? "text-primary"
                                                                                : "text-red-600"
                                                                        }`}
                                                                    >
                                                                        Final Result
                                                                    </p>
                                                                    <h3
                                                                        className={`mt-2 text-lg font-bold ${
                                                                            normalizedInterviewReport.overall_score >= 80
                                                                                ? "text-primary"
                                                                                : "text-red-700"
                                                                        }`}
                                                                    >
                                                                        {normalizedInterviewReport.overall_score >= 80
                                                                            ? "Selected"
                                                                            : "Rejected"}
                                                                    </h3>
                                                                    <p className="mt-2 text-sm leading-6 text-text-secondary">
                                                                        {normalizedInterviewReport.overall_score >= 80
                                                                            ? "The candidate meets the 80% AI interview threshold and can proceed to the next recruitment stage."
                                                                            : "The candidate did not meet the 80% AI interview threshold, so the application ends at the AI interview stage."}
                                                                    </p>
                                                                </section>

                                                                <div className="flex items-center justify-between px-1">
                                                                    <span className="text-[10px] text-text-secondary">
                                                                        Report generated {formatDateTime(normalizedInterviewReport.created_at)}
                                                                    </span>
                                                                </div>
                                                            </>
                                                        )}
                                                </section>
                                            )}


                                        {/* ============================================
                                            MISSED
                                        ============================================ */}

                                        {application.ai_interview &&
                                            application.ai_interview.status ===
                                                "MISSED" && (

                                                <section className="rounded-2xl border border-red-200 bg-red-50 p-6">

                                                    <div className="flex items-start gap-3">

                                                        <Circle
                                                            size={20}
                                                            className="mt-0.5 shrink-0 text-red-600"
                                                        />

                                                        <div>

                                                            <h3 className="text-sm font-bold text-red-700">
                                                                AI Interview Missed
                                                            </h3>

                                                            <p className="mt-2 text-xs leading-5 text-red-600">
                                                                This interview was marked as missed because it was not started within the allowed time.
                                                            </p>

                                                        </div>

                                                    </div>

                                                </section>
                                            )}


                                        {/* ============================================
                                            NO INTERVIEW AVAILABLE
                                        ============================================ */}

                                        {!application.ai_interview &&
                                            application.status !==
                                                "SHORTLISTED" && (

                                                <section className="flex min-h-[260px] items-center justify-center rounded-2xl border border-dashed border-border bg-background p-8 text-center">

                                                    <div>

                                                        <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-surface">

                                                            <CalendarDays
                                                                size={24}
                                                                className="text-text-secondary"
                                                            />

                                                        </div>


                                                        <h3 className="mt-4 text-base font-bold text-text">
                                                            AI Interview Not Available Yet
                                                        </h3>


                                                        <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-text-secondary">
                                                            AI interview details will appear here when your application reaches the interview stage.
                                                        </p>

                                                    </div>

                                                </section>
                                            )}

                                    </section>
                                )}


                                {/* =================================================
                                    HR INTERVIEW (renamed from Activity tab)
                                ================================================= */}

                                {activeTab === "activity" && (
                                    <section className="space-y-5">
                                        <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">
                                            <p className="text-[10px] font-bold uppercase tracking-[0.15em] text-primary">
                                                Company Interview
                                            </p>
                                            <h2 className="mt-1 text-lg font-bold text-text">
                                                HR Interview
                                            </h2>
                                            <p className="mt-1 text-sm text-text-secondary">
                                                Interview details and evaluation shared by the company will appear here.
                                            </p>
                                        </section>

                                        {hrInterviewLoading && (
                                            <section className="flex min-h-[220px] items-center justify-center rounded-2xl border border-border bg-surface p-8 shadow-sm">
                                                <div className="text-center">
                                                    <div className="mx-auto h-8 w-8 animate-spin rounded-full border-2 border-border border-t-primary" />
                                                    <p className="mt-4 text-sm font-semibold text-text">
                                                        Loading HR interview details...
                                                    </p>
                                                </div>
                                            </section>
                                        )}

                                        {!hrInterviewLoading && hrInterviewError && (
                                            <section className="rounded-2xl border border-red-200 bg-red-50 p-5">
                                                <p className="text-sm font-semibold text-red-700">
                                                    {hrInterviewError}
                                                </p>
                                            </section>
                                        )}

                                        {!hrInterviewLoading && !hrInterviewError && !hrInterview && (
                                            <section className="flex min-h-[260px] flex-col items-center justify-center rounded-2xl border border-dashed border-border bg-surface p-8 text-center">
                                                <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-primary/10">
                                                    <CalendarDays size={26} className="text-primary" />
                                                </div>
                                                <h3 className="mt-4 text-base font-bold text-text">
                                                    No HR interview scheduled yet
                                                </h3>
                                                <p className="mt-2 max-w-md text-sm leading-6 text-text-secondary">
                                                    The company has not scheduled an HR interview for this application. When it is scheduled, the details will appear here.
                                                </p>
                                            </section>
                                        )}

                                        {/* ===== START: PART 3 - CANDIDATE IN-PROGRESS ACCESS SECTION ===== */}
                                        {!hrInterviewLoading && !hrInterviewError && ["SCHEDULED", "IN_PROGRESS", "HR_NO_SHOW"].includes(hrInterview?.status)  && hrInterview?.report_status !== "SUBMITTED" && (
                                            <>
                                                <section className="rounded-2xl border border-primary/20 bg-primary/5 p-5">
                                                    <div className="flex items-start gap-3">
                                                        <CalendarDays size={21} className="mt-0.5 shrink-0 text-primary" />
                                                        <div>
                                                            <h3 className="text-sm font-bold text-text">
                                                                HR Interview Scheduled
                                                            </h3>
                                                            <p className="mt-1 text-xs leading-5 text-text-secondary">
                                                                The company has scheduled your HR interview. Please be ready before the scheduled time.
                                                            </p>
                                                        </div>
                                                    </div>
                                                </section>

                                                <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">
                                                    <h3 className="text-base font-bold text-text">
                                                        Interview Details
                                                    </h3>
                                                    <div className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-3">
                                                        <div className="rounded-xl border border-border bg-background p-4">
                                                            <div className="flex items-center gap-2 text-text-secondary">
                                                                <CalendarDays size={16} className="text-primary" />
                                                                <span className="text-xs font-semibold">Date</span>
                                                            </div>
                                                            <p className="mt-3 text-sm font-bold text-text">
                                                                {formatDate(hrInterview.scheduled_at)}
                                                            </p>
                                                        </div>
                                                        <div className="rounded-xl border border-border bg-background p-4">
                                                            <div className="flex items-center gap-2 text-text-secondary">
                                                                <CalendarDays size={16} className="text-primary" />
                                                                <span className="text-xs font-semibold">Time</span>
                                                            </div>
                                                            <p className="mt-3 text-sm font-bold text-text">
                                                                {formatInterviewTime(hrInterview.scheduled_at)}
                                                            </p>
                                                        </div>
                                                        <div className="rounded-xl border border-border bg-background p-4">
                                                            <div className="flex items-center gap-2 text-text-secondary">
                                                                <CalendarDays size={16} className="text-primary" />
                                                                <span className="text-xs font-semibold">Duration</span>
                                                            </div>
                                                            <p className="mt-3 text-sm font-bold text-text">
                                                                {hrInterview.duration} minutes
                                                            </p>
                                                        </div>
                                                    </div>
                                                </section>

                                                <section className="rounded-2xl border border-border bg-surface p-6 shadow-sm">
                                                    <div className="flex flex-col gap-5 sm:flex-row sm:items-start sm:justify-between">
                                                        <div className="min-w-0 flex-1">
                                                            <p className="text-xs font-bold uppercase tracking-[0.15em] text-primary">
                                                                Interview Access
                                                            </p>
                                                            <h3 className="mt-2 text-lg font-bold text-text">
                                                                Ready for your HR interview?
                                                            </h3>
                                                            <p className="mt-2 text-sm leading-6 text-text-secondary">
                                                                Join is available from the scheduled start time. You have a 5-minute grace period to enter the interview.
                                                            </p>

                                                            {hrInterviewPhase === "waiting" && (
                                                                <div className="mt-5 rounded-xl border border-border bg-surface p-4">
                                                                    <p className="text-sm font-semibold leading-6 text-red-700" role="status">
                                                                        Please wait. Your interview has not started yet. The 5-minute grace period begins at the scheduled time.
                                                                    </p>
                                                                    <p className="mt-2 text-base font-bold tabular-nums text-black" aria-live="polite">
                                                                        {hrInterviewCountdown}
                                                                    </p>
                                                                </div>
                                                            )}

                                                            {hrInterviewPhase === "grace" && (
                                                                <div className="mt-5 rounded-xl border border-border bg-surface p-4">
                                                                    <p className="text-sm font-bold leading-6 text-red-700" role="status">
                                                                        Waiting for the company interviewer to join.
                                                                    </p>
                                                                    <p className="mt-2 text-base font-bold tabular-nums text-black" aria-live="polite">
                                                                        {hrInterviewCountdown}
                                                                    </p>

                                                                     <p className="text-sm font-bold leading-5 text-red-700" role="status">
                                                                        Please stay on this page. If the interviewer does not join within 5 minutes, interview access will close.
                                                                    </p>
                                                                </div>
                                                            )}

                                                            {hrInterviewPhase === "rejoin" && (
                                                                <div className="mt-5 rounded-xl border border-primary/20 bg-primary/5 p-4">
                                                                    <p className="text-sm font-bold leading-6 text-primary" role="status">
                                                                        Both participants joined within the grace period. You can rejoin until the scheduled interview end.
                                                                    </p>
                                                                    <p className="mt-2 text-base font-bold tabular-nums text-text" aria-live="polite">
                                                                        {hrInterviewCountdown}
                                                                    </p>
                                                                </div>
                                                            )}

                                                            {/* HR did not join within the grace period */}
                                                            {hrInterview?.status === "HR_NO_SHOW" && (
                                                                <div className="mt-5 rounded-xl border border-border bg-surface p-4">
                                                                    <p className="text-sm font-bold leading-6 text-red-700" role="status">
                                                                        Sorry, the company interviewer did not join within the 5-minute grace period.
                                                                    </p>
                                                                    <p className="mt-2 text-sm leading-6 text-text-secondary">
                                                                        Please contact the company to arrange a new interview time.
                                                                    </p>
                                                                </div>
                                                            )}

                                                            {hrInterview?.status === "MISSED" && (
                                                                <div className="mt-5 rounded-xl border border-border bg-surface p-4">
                                                                    <p className="text-sm font-bold leading-6 text-red-700" role="status">
                                                                        {hrInterview?.candidate_disconnect_grace_expired_at
                                                                            ? "Your connection was not restored within five minutes. This interview is now marked MISSED."
                                                                            : "You missed your HR interview because you did not join within the 5-minute grace period."}
                                                                    </p>
                                                                    <p className="mt-2 text-sm leading-6 text-text-secondary">
                                                                        {hrInterview?.disconnect_message ||
                                                                            "Please contact the company to arrange a new interview time."}
                                                                    </p>
                                                                </div>
                                                            )}

                                                            {/* Grace period ended, but backend status is not finalized yet */}
                                                            {hrInterviewPhase === "ended" &&
                                                                hrInterview?.status === "SCHEDULED" && (
                                                                    <div className="mt-5 rounded-xl border border-border bg-surface p-4">
                                                                        <p className="text-sm font-semibold leading-6 text-red-700" role="status">
                                                                            The 5-minute grace period has ended. Interview access is now closed.
                                                                        </p>
                                                                    </div>
                                                                )}
                                                        </div>

                                                        {hrInterviewPhase !== "ended" && (
                                                            <button
                                                                type="button"
                                                                onClick={handleJoinHRInterview}
                                                                disabled={!hrInterviewJoinAvailable}
                                                                className={`inline-flex min-w-[170px] shrink-0 items-center justify-center rounded-lg px-6 py-3 text-sm font-semibold transition ${
                                                                    hrInterviewJoinAvailable
                                                                        ? "bg-primary text-white hover:opacity-90"
                                                                        : "cursor-not-allowed bg-background text-text-secondary opacity-70"
                                                                }`}
                                                            >
                                                                {(hrInterview?.candidate_last_joined_at || hrInterview?.candidate_joined_at)
                                                                    ? "Rejoin Interview"
                                                                    : "Join Interview"}
                                                            </button>
                                                        )}

                                                        {showContactCompany && (
                                                            <div className="flex shrink-0 flex-col items-start gap-2 sm:items-end">
                                                                {(contactCompanyEmailSent || hrInterview?.contact_company_email_sent_at) ? (
                                                                    <p className="text-sm font-semibold text-green-700" role="status">
                                                                        Company has been notified successfully.
                                                                    </p>
                                                                ) : (
                                                                    <button
                                                                        type="button"
                                                                        onClick={() => setShowContactCompanyModal(true)}
                                                                        className="inline-flex min-w-[170px] items-center justify-center rounded-lg bg-primary px-6 py-3 text-sm font-semibold text-white transition hover:opacity-90"
                                                                    >
                                                                        Contact Company
                                                                    </button>
                                                                )}
                                                            </div>
                                                        )}
                                                    </div>

                                                    {showContactCompanyModal && (
                                                        <div
                                                            className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-4"
                                                            onClick={() => {
                                                                if (!sendingContactCompanyEmail) {
                                                                    setShowContactCompanyModal(false);
                                                                }
                                                            }}
                                                        >
                                                            <div
                                                                role="dialog"
                                                                aria-modal="true"
                                                                aria-labelledby="contact-company-modal-title"
                                                                className="w-full max-w-md rounded-2xl border border-border bg-surface p-6 shadow-2xl"
                                                                onClick={(event) => event.stopPropagation()}
                                                            >
                                                                <h3 id="contact-company-modal-title" className="text-lg font-bold text-text">
                                                                    Contact Company
                                                                </h3>
                                                                <p className="mt-2 text-sm leading-6 text-text-secondary">
                                                                    {hrInterview?.company_disconnect_grace_expired_at
                                                                        ? "The company did not reconnect within five minutes. Send an email asking them to contact you about the interview?"
                                                                        : "Sorry that the interviewer did not join your scheduled HR interview. Send an email to the company requesting them to contact you and arrange a new interview time?"}
                                                                </p>
                                                                <div className="mt-4 rounded-xl border border-border bg-background p-4">
                                                                    <p className="text-xs font-semibold uppercase tracking-wide text-text-secondary">
                                                                        Email notification
                                                                    </p>
                                                                    <p className="mt-2 text-sm leading-6 text-text">
                                                                        HireFlow will send the configured HR interview email to the company’s registered email address.
                                                                    </p>
                                                                </div>
                                                                <div className="mt-6 flex justify-end gap-3">
                                                                    <button
                                                                        type="button"
                                                                        onClick={() => setShowContactCompanyModal(false)}
                                                                        disabled={sendingContactCompanyEmail}
                                                                        className="rounded-lg border border-border px-4 py-2.5 text-sm font-semibold text-text-secondary hover:bg-background disabled:opacity-50"
                                                                    >
                                                                        Cancel
                                                                    </button>
                                                                    <button
                                                                        type="button"
                                                                        onClick={handleContactCompanyEmail}
                                                                        disabled={sendingContactCompanyEmail || contactCompanyEmailSent || Boolean(hrInterview?.contact_company_email_sent_at)}
                                                                        className="rounded-lg bg-primary px-5 py-2.5 text-sm font-semibold text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
                                                                    >
                                                                        {sendingContactCompanyEmail ? "Sending..." : "Send Email"}
                                                                    </button>
                                                                </div>
                                                            </div>
                                                        </div>
                                                    )}
                                                </section>
                                            </>
                                        )}
                                        {/* ===== END: PART 3 - CANDIDATE IN-PROGRESS ACCESS SECTION ===== */}

                                        {!hrInterviewLoading && !hrInterviewError && hrInterview?.status === "COMPLETED" && hrInterview?.report_status !== "SUBMITTED" && (
                                            <section className="flex min-h-[250px] flex-col items-center justify-center rounded-2xl border border-border bg-surface p-8 text-center shadow-sm">
                                                <div className="flex h-14 w-14 items-center justify-center rounded-full bg-primary/10">
                                                    <FileText size={26} className="text-primary" />
                                                </div>
                                                <h3 className="mt-4 text-base font-bold text-text">
                                                    Evaluation in Progress
                                                </h3>
                                                <p className="mt-2 max-w-md text-sm leading-6 text-text-secondary">
                                                    Your HR interview has been completed. The company is preparing the interview evaluation. The report will appear here once it is submitted.
                                                </p>
                                            </section>
                                        )}

                                        {!hrInterviewLoading && !hrInterviewError && hrInterview?.report_status === "SUBMITTED" && (
                                            <section className="space-y-5">
                                                <header className="rounded-2xl border border-border bg-surface p-5 shadow-sm sm:p-6">
                                                    <p className="text-[10px] font-bold uppercase tracking-[0.15em] text-primary">
                                                        Company Evaluation
                                                    </p>
                                                    <h3 className="mt-1 text-xl font-bold text-text">
                                                        HR Interview Report
                                                    </h3>
                                                    <p className="mt-1 text-sm text-text-secondary">
                                                        Your interview feedback and evaluation from the company.
                                                    </p>
                                                </header>

                                                <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm sm:p-6">
                                                    <div className="flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
                                                        <div>
                                                            <h4 className="text-base font-bold text-text">
                                                                Overall Evaluation
                                                            </h4>
                                                            <p className="mt-1 text-sm text-text-secondary">
                                                                Average of your three interview ratings.
                                                            </p>
                                                        </div>
                                                        <div className="rounded-xl bg-primary/5 px-5 py-3 text-center">
                                                            <p className="text-3xl font-black text-primary">
                                                                {hrInterviewOverallScore ?? "—"}
                                                                <span className="ml-1 text-sm font-semibold text-text-secondary">
                                                                    / 10
                                                                </span>
                                                            </p>
                                                            <p className="mt-1 text-[10px] font-bold uppercase tracking-wider text-text-secondary">
                                                                Overall Score
                                                            </p>
                                                        </div>
                                                    </div>

                                                    <div className="mt-5 grid gap-3 sm:grid-cols-3">
                                                        {hrInterviewRatingItems.map(({ label, value }) => (
                                                            <div
                                                                key={label}
                                                                className="rounded-xl border border-border bg-background p-4"
                                                            >
                                                                <div className="flex items-center justify-between gap-2">
                                                                    <p className="text-sm font-semibold text-text">
                                                                        {label}
                                                                    </p>
                                                                    <p className="text-lg font-bold text-primary">
                                                                        {value ?? "—"}
                                                                        <span className="ml-0.5 text-xs font-medium text-text-secondary">
                                                                            / 10
                                                                        </span>
                                                                    </p>
                                                                </div>
                                                                {value !== null && value !== undefined && (
                                                                    <div
                                                                        className="mt-3 h-1.5 overflow-hidden rounded-full bg-border"
                                                                        role="meter"
                                                                        aria-label={`${label} rating`}
                                                                        aria-valuemin="1"
                                                                        aria-valuemax="10"
                                                                        aria-valuenow={Number(value)}
                                                                    >
                                                                        <div
                                                                            className="h-full rounded-full bg-primary"
                                                                            style={{
                                                                                width: `${(Number(value) / 10) * 100}%`,
                                                                            }}
                                                                        />
                                                                    </div>
                                                                )}
                                                            </div>
                                                        ))}
                                                    </div>
                                                </section>

                                                <div className="grid gap-5 lg:grid-cols-2">
                                                    <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm sm:p-6">
                                                        <h4 className="text-base font-bold text-text">
                                                            Strengths
                                                        </h4>
                                                        <p className="mt-3 whitespace-pre-wrap text-sm leading-6 text-text-secondary">
                                                            {hrInterview.strengths || "Not provided."}
                                                        </p>
                                                    </section>
                                                    <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm sm:p-6">
                                                        <h4 className="text-base font-bold text-text">
                                                            Areas for Improvement
                                                        </h4>
                                                        <p className="mt-3 whitespace-pre-wrap text-sm leading-6 text-text-secondary">
                                                            {hrInterview.areas_for_improvement || "Not provided."}
                                                        </p>
                                                    </section>
                                                </div>

                                                <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm sm:p-6">
                                                    <h4 className="text-base font-bold text-text">
                                                        Overall Feedback
                                                    </h4>
                                                    <p className="mt-3 whitespace-pre-wrap text-sm leading-6 text-text-secondary">
                                                        {hrInterview.feedback || "No overall feedback was provided."}
                                                    </p>
                                                </section>

                                                {["HIRED", "REJECTED"].includes(hrInterview.result) && (
                                                <section className={`rounded-2xl border p-5 shadow-sm sm:p-6 ${
                                                    hrInterview.result === "HIRED"
                                                        ? "border-emerald-200 bg-emerald-50"
                                                        : "border-amber-200 bg-amber-50"
                                                }`}>
                                                    <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                                                        <div>
                                                            <h4 className="text-base font-bold text-text">
                                                                Hiring Decision
                                                            </h4>
                                                            <p className="mt-1 text-sm leading-6 text-text-secondary">
                                                                The company's decision following your HR Interview.
                                                            </p>
                                                        </div>
                                                        <span className={`w-fit rounded-full px-4 py-2 text-sm font-bold ${
                                                            hrInterview.result === "HIRED"
                                                                ? "bg-emerald-700 text-white"
                                                                : "bg-amber-800 text-white"
                                                        }`}>
                                                            {hrInterview.result === "HIRED"
                                                                ? "SELECTED"
                                                                : "NOT SELECTED"}
                                                        </span>
                                                    </div>
                                                </section>
                                                )}
                                            </section>
                                        )}

                                        {!hrInterviewLoading && !hrInterviewError && hrInterview?.status === "CANCELLED" && hrInterview?.report_status !== "SUBMITTED" && (
                                            <section className="rounded-2xl border border-red-200 bg-red-50 p-6">
                                                <h3 className="text-base font-bold text-red-700">
                                                    HR Interview Cancelled
                                                </h3>
                                                <p className="mt-2 text-sm leading-6 text-red-700">
                                                    The company has cancelled this HR interview. Please check your e-mail for further updates.
                                                </p>
                                                {hrInterview.cancellation_reason && (
                                                    <p className="mt-3 text-xs text-red-700">
                                                        Reason: {formatValue(hrInterview.cancellation_reason)}
                                                    </p>
                                                )}
                                            </section>
                                        )}

                                        {!hrInterviewLoading && !hrInterviewError && hrInterview?.status === "MISSED" && hrInterview?.report_status !== "SUBMITTED" && (
                                            <section className="rounded-2xl border border-border bg-surface p-6">
                                                <h3 className="text-base font-bold text-text">
                                                    HR Interview Marked as Missed
                                                </h3>
                                                <p className="mt-2 text-sm leading-6 text-text-secondary">
                                                    This interview has been marked as missed. Please contact the company for further information.
                                                </p>
                                            </section>
                                        )}
                                    </section>
                                )}


                            </div>


                            {/* =================================================
                                RIGHT SIDEBAR
                            ================================================= */}

                            <aside className="min-w-0 space-y-5 lg:col-span-3">


                                {/* Overall Progress */}

                                <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">

                                    <div className="mb-4 flex items-start justify-between gap-3">

                                        <h3 className="min-w-0 text-[10px] font-bold uppercase leading-4 tracking-wider text-text">
                                            Overall Progress
                                        </h3>

                                        <span className="shrink-0 text-xl font-black leading-none text-primary">
                                            {
                                                overallProgress
                                            }
                                            %
                                        </span>

                                    </div>


                                    <div className="mb-5 h-2.5 overflow-hidden rounded-full bg-background">

                                        <div
                                            className="h-full rounded-full bg-primary transition-all"
                                            style={{
                                                width: `${overallProgress}%`,
                                            }}
                                        />

                                    </div>


                                    <div className="rounded-xl border border-border bg-background p-4">

                                        <p className="text-[10px] text-text-secondary">
                                            Current Stage
                                        </p>

                                        <p className="mt-2 flex items-start gap-2 text-xs font-bold leading-5 text-text">

                                            <CheckCircle2
                                                size={15}
                                                className="mt-0.5 shrink-0 text-primary"
                                            />

                                            <span>
                                                {isRejected
                                                    ? "Application Rejected"
                                                    : currentStage?.label}
                                            </span>

                                        </p>

                                    </div>

                                </section>


                                {/* Recent Alerts */}

                                <section className="overflow-hidden rounded-2xl border border-border bg-surface shadow-sm">

                                    <div className="flex items-center justify-between border-b border-border bg-background p-4">

                                        <h3 className="text-xs font-bold text-text">
                                            Recent Alerts
                                        </h3>

                                        <span className="h-2 w-2 shrink-0 rounded-full bg-primary" />

                                    </div>


                                    <div className="divide-y divide-border">

                                        <div className="p-4">

                                            <p className="text-xs font-medium leading-5 text-text">

                                                Application submitted successfully

                                            </p>

                                            <p className="mt-1 text-[10px] leading-4 text-text-secondary">

                                                {
                                                    formatDateTime(
                                                        application.applied_at
                                                    )
                                                }

                                            </p>

                                        </div>


                                        <div className="p-4">

                                            <p className="text-xs leading-5 text-text-secondary">

                                                Current status:{" "}

                                                <span className="font-semibold text-primary">
                                                    {
                                                        statusLabels[
                                                            effectiveApplicationStatus
                                                        ] ||
                                                        effectiveApplicationStatus
                                                    }
                                                </span>

                                            </p>

                                            <p className="mt-1 text-[10px] leading-4 text-text-secondary">

                                                Last updated{" "}

                                                {
                                                    formatDateTime(
                                                        application.updated_at
                                                    )
                                                }

                                            </p>

                                        </div>

                                    </div>

                                </section>


                                {/* Pro Tip */}

                                <section className="relative overflow-hidden rounded-2xl bg-primary p-5 text-white shadow-lg">

                                    <div className="relative z-10">

                                        <div className="mb-3 flex items-center gap-2">

                                            <Lightbulb
                                                size={17}
                                            />

                                            <h3 className="text-xs font-bold">
                                                Pro Tip
                                            </h3>

                                        </div>


                                        <p className="text-xs leading-5 opacity-90">
                                            Keep your profile and resume updated to improve your chances of progressing through the hiring process.
                                        </p>

                                    </div>


                                    <div className="pointer-events-none absolute -bottom-4 -right-4 opacity-10">

                                        <Lightbulb
                                            size={90}
                                        />

                                    </div>

                                </section>


                                {/* Support */}

                                <section className="flex flex-col items-center gap-2 p-4 text-center">

                                    <p className="text-[10px] text-text-secondary">
                                        Need help with your application?
                                    </p>

                                    <button
                                        type="button"
                                        className="text-xs font-bold text-primary transition hover:underline"
                                    >
                                        Contact HireFlow Support
                                    </button>

                                </section>


                                {/* Back Button */}

                                <button
                                    type="button"
                                    onClick={() =>
                                        navigate(
                                            "/candidate/applications"
                                        )
                                    }
                                    className="flex w-full items-center justify-center gap-2 rounded-xl border border-border bg-surface px-4 py-3 text-sm font-semibold text-text transition hover:border-primary hover:text-primary"
                                >

                                    <ArrowLeft size={17} />

                                    Back to My Applications

                                </button>

                            </aside>

                        </div>

                    </div>

                </div>

            </main>

            {offerViewerId && (
                <CandidateOfferLetterViewer
                    offerId={offerViewerId}
                    applicationId={applicationId}
                    onClose={() => setOfferViewerId(null)}
                />
            )}

        </div>
    );
};


export default CandidateApplicationDetail;
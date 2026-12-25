import { useCallback, useEffect, useRef, useState } from "react";
import {
  BarChart3,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  CircleDollarSign,
  CreditCard,
  Download,
  RefreshCw,
  Timer,
  X,
} from "lucide-react";

import {
  downloadCompanySubscriptionInvoice,
  getCompanySubscriptionPaymentHistory,
} from "../../../services/company/subscriptionService";
import {
  downloadAdminSubscriptionInvoice,
  getAdminPaymentHistory,
} from "../../../services/admin/subscriptionService";
import {
  formatPaymentHistoryDate,
  getPaymentHistoryPlanLabel,
  getPaymentHistoryPlanRowClassName,
  getPaymentHistoryStatusPresentation,
  getPaymentHistoryTransactionDetails,
  isPaymentInvoiceAvailable,
  normalizePaymentHistoryResponse,
  submitPaymentInvoiceDownload,
  triggerInvoiceBlobDownload,
} from "./companyPaymentHistoryState";

const PAYMENT_HISTORY_PAGE_SIZE = 10;
const ADMIN_PAYMENT_HISTORY_PAGE_SIZE = 6;

function getErrorMessage(error) {
  const detail = error?.response?.data?.detail;
  if (typeof detail === "string" && detail.trim()) {
    return detail;
  }

  const message = error?.message;
  if (typeof message === "string" && message.trim()) {
    return message;
  }

  return "Payment history could not be loaded. Please try again.";
}

function getTransactionKey(transaction, index) {
  if (Number.isSafeInteger(transaction?.payment_id)) {
    return `payment-${transaction.payment_id}`;
  }

  return [
    transaction?.razorpay_order_id || "",
    transaction?.razorpay_payment_id || "",
    transaction?.payment_date || transaction?.created_at || index,
  ].join(":");
}

function PaymentStatusBadge({ status }) {
  const presentation = getPaymentHistoryStatusPresentation(status);
  return (
    <span
      className={`inline-flex whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-semibold ${presentation.className}`}
    >
      {presentation.label}
    </span>
  );
}

function HistorySummaryCard({ title, value, description, icon: Icon }) {
  return (
    <article className="rounded-2xl border border-border bg-surface p-4 shadow-sm sm:p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-sm font-medium text-text-secondary">{title}</p>
          <p className="mt-2 text-2xl font-bold tracking-tight text-text">
            {value.toLocaleString()}
          </p>
          <p className="mt-1 text-xs leading-5 text-text-secondary">
            {description}
          </p>
        </div>
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
          <Icon aria-hidden="true" size={19} />
        </span>
      </div>
    </article>
  );
}

function HistorySummarySkeleton() {
  return (
    <div
      role="status"
      aria-label="Loading transaction summary"
      className="h-28 animate-pulse rounded-2xl border border-border bg-background"
    />
  );
}

function DetailRow({ label, children }) {
  return (
    <div className="grid gap-1 border-b border-border py-3 last:border-b-0 sm:grid-cols-[minmax(8rem,0.7fr)_minmax(0,1.3fr)] sm:gap-4">
      <dt className="text-sm font-medium text-text-secondary">{label}</dt>
      <dd className="min-w-0 break-words text-sm text-text">{children}</dd>
    </div>
  );
}

function PaymentDetailsDialog({
  transaction,
  onClose,
  requestInvoice = downloadCompanySubscriptionInvoice,
}) {
  const [invoiceDownloading, setInvoiceDownloading] = useState(false);
  const [invoiceDownloadError, setInvoiceDownloadError] = useState("");
  const invoiceDownloadInFlightRef = useRef(false);

  useEffect(() => {
    if (!transaction) {
      return undefined;
    }

    const handleKeyDown = (event) => {
      if (event.key === "Escape" && !invoiceDownloading) {
        onClose();
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [invoiceDownloading, onClose, transaction]);

  if (!transaction) {
    return null;
  }

  const handleInvoiceDownload = () => {
    void submitPaymentInvoiceDownload({
      transaction,
      inFlightRef: invoiceDownloadInFlightRef,
      requestInvoice,
      saveInvoice: triggerInvoiceBlobDownload,
      onStart: () => {
        setInvoiceDownloading(true);
        setInvoiceDownloadError("");
      },
      onError: (error) => {
        const message = error?.message;
        setInvoiceDownloadError(
          typeof message === "string" && message.trim()
            ? message
            : "Invoice download failed. Please try again."
        );
      },
      onSettled: () => setInvoiceDownloading(false),
    });
  };

  const details = getPaymentHistoryTransactionDetails(transaction);
  const shouldShowPlanName =
    details.planName && details.planName !== details.targetPlanName;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 px-4 py-6"
      onMouseDown={(event) => {
        if (!invoiceDownloading && event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="company-payment-details-title"
        className="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-2xl border border-border bg-surface p-5 shadow-xl sm:p-7"
      >
        <header className="flex items-start justify-between gap-4">
          <div className="flex min-w-0 items-start gap-3">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
              <CreditCard aria-hidden="true" size={19} />
            </span>
            <div className="min-w-0">
              <h2
                id="company-payment-details-title"
                className="text-lg font-bold text-text"
              >
                Payment details
              </h2>
              <p className="mt-1 text-sm text-text-secondary">
                {details.typeLabel}
              </p>
            </div>
          </div>
          <button
            type="button"
            autoFocus
            onClick={onClose}
            disabled={invoiceDownloading}
            aria-label="Close payment details"
            className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-border text-text-secondary transition hover:bg-background hover:text-text focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:cursor-not-allowed disabled:opacity-60"
          >
            <X aria-hidden="true" size={18} />
          </button>
        </header>

        <dl className="mt-5 divide-y divide-border border-y border-border">
          {transaction.payment_id && (
            <DetailRow label="Payment ID">{transaction.payment_id}</DetailRow>
          )}
          <DetailRow label="Transaction category">
            {details.typeLabel}
          </DetailRow>
          {transaction.company_name && (
            <DetailRow label="Company">{transaction.company_name}</DetailRow>
          )}
          {details.paymentTypeLabel && (
            <DetailRow label="Payment type">
              {details.paymentTypeLabel}
            </DetailRow>
          )}
          {shouldShowPlanName && (
            <DetailRow label="Plan">{details.planName}</DetailRow>
          )}
          {details.aiCreditPackName && (
            <DetailRow label="AI credit package">
              {details.aiCreditPackName}
            </DetailRow>
          )}
          {details.aiCreditCredits !== null && (
            <DetailRow label="Credits purchased">
              {details.aiCreditCredits.toLocaleString()}
            </DetailRow>
          )}
          {details.sourcePlanName && (
            <DetailRow label="Source plan">
              {details.sourcePlanName}
            </DetailRow>
          )}
          {details.targetPlanName && (
            <DetailRow label="Target plan">
              {details.targetPlanName}
            </DetailRow>
          )}
          <DetailRow label="Amount">
            {details.amountLabel}
            {details.currency && (
              <span className="ml-1 text-text-secondary">
                ({details.currency})
              </span>
            )}
          </DetailRow>
          <DetailRow label="Payment status">
            <PaymentStatusBadge status={transaction.status} />
          </DetailRow>
          <DetailRow label="Payment date">
            {formatPaymentHistoryDate(details.paymentDate)}
          </DetailRow>
          {details.razorpayOrderId && (
            <DetailRow label="Razorpay order ID">
              {details.razorpayOrderId}
            </DetailRow>
          )}
          {details.razorpayPaymentId && (
            <DetailRow label="Razorpay payment ID">
              {details.razorpayPaymentId}
            </DetailRow>
          )}
        </dl>

        {isPaymentInvoiceAvailable(transaction) && (
          <div className="mt-5">
            {invoiceDownloadError && (
              <p
                role="alert"
                className="mb-3 rounded-lg border border-error/20 bg-error/5 px-3 py-2 text-sm text-error"
              >
                {invoiceDownloadError}
              </p>
            )}
            <button
              type="button"
              onClick={handleInvoiceDownload}
              disabled={invoiceDownloading}
              aria-busy={invoiceDownloading}
              className="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white transition hover:bg-primary-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:cursor-not-allowed disabled:opacity-60"
            >
              {invoiceDownloading ? (
                <span
                  aria-hidden="true"
                  className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white"
                />
              ) : (
                <Download aria-hidden="true" size={16} />
              )}
              {invoiceDownloading ? "Downloading invoice..." : "Download invoice"}
            </button>
          </div>
        )}
      </section>
    </div>
  );
}

function CompanyPaymentHistory({
  adminView = false,
  companyHistoryView = false,
  refreshToken = 0,
}) {
  const [history, setHistory] = useState(null);
  const [currentPage, setCurrentPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selectedTransaction, setSelectedTransaction] = useState(null);
  const [filterInputs, setFilterInputs] = useState({
    search: "",
    status: "",
    transactionType: "",
    startDate: "",
    endDate: "",
  });
  const [filters, setFilters] = useState({
    search: "",
    status: "",
    transactionType: "",
    startDate: "",
    endDate: "",
  });
  const requestInFlightRef = useRef(false);
  const activeRequestControllerRef = useRef(null);
  const retryPageRef = useRef(1);
  const showHistoryDashboard = adminView || companyHistoryView;

  const loadHistory = useCallback(async (requestedPage = 1) => {
    if (requestInFlightRef.current) {
      return false;
    }

    requestInFlightRef.current = true;
    const requestController = new AbortController();
    activeRequestControllerRef.current = requestController;
    retryPageRef.current = requestedPage;
    setLoading(true);
    setError("");

    try {
      const response = adminView
        ? await getAdminPaymentHistory({
            page: requestedPage,
            pageSize: ADMIN_PAYMENT_HISTORY_PAGE_SIZE,
            ...filters,
            signal: requestController.signal,
          })
        : await getCompanySubscriptionPaymentHistory({
            page: requestedPage,
            page_size: PAYMENT_HISTORY_PAGE_SIZE,
            ...(companyHistoryView ? filters : {}),
            signal: requestController.signal,
          });
      if (requestController.signal.aborted) {
        return false;
      }

      const normalizedResponse =
        normalizePaymentHistoryResponse(response);
      if (showHistoryDashboard && !normalizedResponse.summary) {
        throw new Error("The transaction summary response was invalid.");
      }
      setHistory(normalizedResponse);
      setCurrentPage(normalizedResponse.current_page);
      retryPageRef.current = normalizedResponse.current_page;
      return true;
    } catch (requestError) {
      if (requestController.signal.aborted) {
        return false;
      }

      setError(getErrorMessage(requestError));
      return false;
    } finally {
      if (activeRequestControllerRef.current === requestController) {
        activeRequestControllerRef.current = null;
        requestInFlightRef.current = false;
        if (!requestController.signal.aborted) {
          setLoading(false);
        }
      }
    }
  }, [adminView, companyHistoryView, filters, showHistoryDashboard]);

  useEffect(() => {
    let cancelled = false;
    queueMicrotask(() => {
      if (!cancelled) {
        void loadHistory(1);
      }
    });

    return () => {
      cancelled = true;
      activeRequestControllerRef.current?.abort();
    };
  }, [loadHistory, refreshToken]);

  const closeDetails = useCallback(() => {
    setSelectedTransaction(null);
  }, []);

  const applyFilters = (event) => {
    event.preventDefault();
    if (
      filterInputs.startDate &&
      filterInputs.endDate &&
      filterInputs.startDate > filterInputs.endDate
    ) {
      setError("End date must be on or after the start date.");
      return;
    }
    if (requestInFlightRef.current) {
      activeRequestControllerRef.current?.abort();
      requestInFlightRef.current = false;
    }
    setHistory(null);
    setCurrentPage(1);
    setError("");
    setFilters({ ...filterInputs });
  };

  const clearFilters = () => {
    const defaultFilters = {
      search: "",
      status: "",
      transactionType: "",
      startDate: "",
      endDate: "",
    };
    const filtersWereChanged = Object.keys(defaultFilters).some(
      (key) => filters[key] !== defaultFilters[key]
    );
    if (requestInFlightRef.current) {
      activeRequestControllerRef.current?.abort();
      requestInFlightRef.current = false;
    }
    setFilterInputs(defaultFilters);
    setHistory(null);
    setCurrentPage(1);
    setError("");
    setFilters(defaultFilters);
    if (!filtersWereChanged) {
      void loadHistory(1);
    }
  };

  const changePage = (page) => {
    if (
      requestInFlightRef.current ||
      !history ||
      page < 1 ||
      page > history.total_pages
    ) {
      return;
    }
    void loadHistory(page);
  };

  return (
    <section
      aria-labelledby="company-payment-history-heading"
      aria-busy={loading}
      className="overflow-hidden rounded-2xl border border-border bg-surface shadow-sm"
    >
      <header className="flex flex-col gap-3 border-b border-border px-5 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
        <div>
          <h2
            id="company-payment-history-heading"
            className="text-lg font-bold text-text"
          >
            {showHistoryDashboard ? "Subscription History" : "Payment History"}
          </h2>
          <p className="mt-1 text-sm text-text-secondary">
            {adminView
              ? "View subscription and AI credit purchase payment records across all companies."
              : companyHistoryView
                ? "Review your company's subscription and AI credit transactions."
                : "View subscription payments and AI credit purchases for your company."}
          </p>
        </div>
        <button
          type="button"
          onClick={() =>
            void loadHistory(history?.current_page || currentPage)
          }
          disabled={loading}
          className="inline-flex min-h-10 items-center justify-center gap-2 self-start rounded-lg border border-border bg-surface px-3.5 py-2 text-sm font-semibold text-primary transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-60 sm:self-auto"
        >
          <RefreshCw
            aria-hidden="true"
            className={loading ? "animate-spin" : ""}
            size={16}
          />
          Refresh
        </button>
      </header>

      {showHistoryDashboard && (
        <section
          aria-label="Transaction summary"
          aria-busy={loading}
          className="grid grid-cols-1 gap-3 border-b border-border bg-background/30 p-4 sm:grid-cols-2 lg:grid-cols-4 sm:p-5"
        >
          {loading && !history?.summary ? (
            Array.from({ length: 4 }, (_item, index) => (
              <HistorySummarySkeleton key={index} />
            ))
          ) : history?.summary ? (
            <>
              <HistorySummaryCard
                title="Today's Transactions"
                value={history.summary.today_transactions}
                description={
                  companyHistoryView
                    ? "Your company records created today."
                    : "Records created today in the filtered results."
                }
                icon={CalendarDays}
              />
              <HistorySummaryCard
                title="Total Transactions"
                value={history.summary.total_transactions}
                description={
                  companyHistoryView
                    ? "Payment records for your company."
                    : "Payment records matching these filters."
                }
                icon={BarChart3}
              />
              <HistorySummaryCard
                title="Successful Payments"
                value={history.summary.successful_payments}
                description="Verified successful payments in these results."
                icon={CircleDollarSign}
              />
              <HistorySummaryCard
                title="Pending / Failed Payments"
                value={history.summary.pending_failed_payments}
                description="Payments not yet completed or marked failed."
                icon={Timer}
              />
            </>
          ) : (
            Array.from({ length: 4 }, (_item, index) => (
              <div
                key={index}
                aria-hidden="true"
                className="flex h-28 items-center justify-center rounded-2xl border border-border bg-surface text-2xl font-semibold text-text-secondary"
              >
                —
              </div>
            ))
          )}
        </section>
      )}

      {showHistoryDashboard && (
        <form
          onSubmit={applyFilters}
          className="grid gap-3 border-b border-border p-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-[minmax(0,1fr)_160px_180px_160px_160px_auto_auto]"
        >
          <label>
            <span className="sr-only">
              {adminView
                ? "Search company or transaction ID"
                : "Search transaction ID"}
            </span>
            <input
              value={filterInputs.search}
              onChange={(event) =>
                setFilterInputs((previous) => ({
                  ...previous,
                  search: event.target.value,
                }))
              }
              placeholder={
                adminView
                  ? "Company or transaction ID"
                  : "Transaction ID"
              }
              className="min-h-10 w-full rounded-lg border border-border bg-background px-3 text-sm text-text outline-none focus:border-primary"
            />
          </label>
          <label>
            <span className="sr-only">Filter payment status</span>
            <select
              value={filterInputs.status}
              onChange={(event) =>
                setFilterInputs((previous) => ({
                  ...previous,
                  status: event.target.value,
                }))
              }
              className="min-h-10 w-full rounded-lg border border-border bg-background px-3 text-sm text-text"
            >
              <option value="">All statuses</option>
              <option value="PENDING">Pending</option>
              <option value="SUCCESS">Success</option>
              <option value="FAILED">Failed</option>
              <option value="REFUNDED">Refunded</option>
            </select>
          </label>
          <label>
            <span className="sr-only">Filter transaction type</span>
            <select
              value={filterInputs.transactionType}
              onChange={(event) =>
                setFilterInputs((previous) => ({
                  ...previous,
                  transactionType: event.target.value,
                }))
              }
              className="min-h-10 w-full rounded-lg border border-border bg-background px-3 text-sm text-text"
            >
              <option value="">All transaction types</option>
              <option value="NEW_SUBSCRIPTION">New Subscription</option>
              <option value="UPGRADE">Upgrade</option>
              <option value="DOWNGRADE">Downgrade</option>
              <option value="RENEWAL">Renewal</option>
              <option value="AI_CREDIT_PACK">AI Credit Purchase</option>
            </select>
          </label>
          <label>
            <span className="sr-only">Filter start date</span>
            <input
              type="date"
              value={filterInputs.startDate}
              onChange={(event) =>
                setFilterInputs((previous) => ({
                  ...previous,
                  startDate: event.target.value,
                }))
              }
              aria-label="Start date"
              className="min-h-10 w-full rounded-lg border border-border bg-background px-3 text-sm text-text"
            />
          </label>
          <label>
            <span className="sr-only">Filter end date</span>
            <input
              type="date"
              value={filterInputs.endDate}
              onChange={(event) =>
                setFilterInputs((previous) => ({
                  ...previous,
                  endDate: event.target.value,
                }))
              }
              aria-label="End date"
              className="min-h-10 w-full rounded-lg border border-border bg-background px-3 text-sm text-text"
            />
          </label>
          <button
            type="submit"
            disabled={loading}
            className="min-h-10 rounded-lg bg-primary px-4 text-sm font-semibold text-white transition hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-60"
          >
            Apply filters
          </button>
          <button
            type="button"
            onClick={clearFilters}
            disabled={loading}
            className="min-h-10 rounded-lg border border-border px-4 text-sm font-semibold text-text-secondary transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-60"
          >
            Clear filters
          </button>
        </form>
      )}

      {error && (
        <div
          role="alert"
          className="m-4 flex flex-col gap-3 rounded-xl border border-error/20 bg-error/5 p-4 sm:m-5 sm:flex-row sm:items-center sm:justify-between"
        >
          <p className="text-sm leading-6 text-error">{error}</p>
          <button
            type="button"
            onClick={() => void loadHistory(retryPageRef.current)}
            disabled={loading}
            className="inline-flex min-h-9 shrink-0 items-center justify-center rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white transition hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-60"
          >
            Retry
          </button>
        </div>
      )}

      {loading && !history && (
        <div
          role="status"
          aria-live="polite"
          className="flex min-h-40 items-center justify-center gap-3 px-5 py-10 text-sm text-text-secondary"
        >
          <span className="h-5 w-5 animate-spin rounded-full border-2 border-primary/20 border-t-primary" />
          Loading payment history...
        </div>
      )}

      {!loading && history?.total_count === 0 && (
        <div className="flex min-h-48 flex-col items-center justify-center px-6 py-10 text-center">
          <span className="flex h-12 w-12 items-center justify-center rounded-xl bg-primary/10 text-primary">
            <CreditCard aria-hidden="true" size={22} />
          </span>
          <h3 className="mt-4 text-base font-semibold text-text">
            No payment history yet
          </h3>
          <p className="mt-1 max-w-md text-sm leading-6 text-text-secondary">
            Completed and pending subscription transactions and AI credit purchases will appear here.
          </p>
        </div>
      )}

      {history && history.results.length === 0 && history.total_count > 0 && (
        <p className="px-5 py-8 text-center text-sm text-text-secondary">
          There are no transactions on this page.
        </p>
      )}

      {history && history.results.length > 0 && (
        <>
          <div className="hidden overflow-x-auto md:block">
            <table className="min-w-full">
              <thead className="bg-background/70">
                <tr className="border-b border-border">
                  {adminView && (
                    <th className="px-5 py-3 text-left text-xs font-semibold uppercase tracking-wide text-text-secondary">
                      Company
                    </th>
                  )}
                  <th className="px-5 py-3 text-left text-xs font-semibold uppercase tracking-wide text-text-secondary">
                    Transaction date
                  </th>
                  <th className="px-5 py-3 text-left text-xs font-semibold uppercase tracking-wide text-text-secondary">
                    Transaction type
                  </th>
                  <th className="px-5 py-3 text-left text-xs font-semibold uppercase tracking-wide text-text-secondary">
                    Plan or package details
                  </th>
                  <th className="px-5 py-3 text-left text-xs font-semibold uppercase tracking-wide text-text-secondary">
                    Amount
                  </th>

                  <th className="px-5 py-3 text-left text-xs font-semibold uppercase tracking-wide text-text-secondary">
                    Payment status
                  </th>
                  {showHistoryDashboard && (
                    <th className="px-5 py-3 text-left text-xs font-semibold uppercase tracking-wide text-text-secondary">
                      Transaction ID
                    </th>
                  )}
                  <th className="w-36 min-w-[9rem] px-4 py-3 text-right text-xs font-semibold uppercase tracking-wide text-text-secondary">
                    Details
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {history.results.map((transaction, index) => {
                  const details =
                    getPaymentHistoryTransactionDetails(transaction);
                  const planRowClass = adminView
                    ? getPaymentHistoryPlanRowClassName(transaction)
                    : null;
                  return (
                    <tr
                      key={getTransactionKey(transaction, index)}
                      className={`transition-colors ${
                        planRowClass || "hover:bg-background/50"
                      }`}
                    >
                      {adminView && (
                        <td className="whitespace-nowrap px-5 py-4 text-sm font-medium text-text">
                          {transaction.company_name}
                        </td>
                      )}
                      <td className="whitespace-nowrap px-5 py-4 text-sm text-text-secondary">
                        {details.formattedPaymentDate}
                      </td>
                      <td className="px-5 py-4">
                        <p className="text-sm font-semibold text-text">
                          {details.typeLabel}
                        </p>
                        {details.paymentTypeLabel &&
                          details.paymentTypeLabel !== details.typeLabel && (
                            <p className="mt-1 text-xs text-text-secondary">
                              {details.paymentTypeLabel}
                            </p>
                          )}
                      </td>
                      <td className="px-5 py-4 text-sm text-text-secondary">
                        {getPaymentHistoryPlanLabel(transaction) ||
                          "Plan details unavailable"}
                      </td>
                      <td className="whitespace-nowrap px-5 py-4 text-sm font-semibold text-text">
                        {details.amountLabel}
                      </td>

                      <td className="px-5 py-4">
                        <PaymentStatusBadge status={transaction.status} />
                      </td>
                      {showHistoryDashboard && (
                        <td className="whitespace-nowrap px-5 py-4 text-sm font-medium text-text">
                          #{transaction.payment_id}
                        </td>
                      )}
                      <td className="w-36 min-w-[9rem] whitespace-nowrap px-4 py-4 text-right align-middle">
                        <button
                          type="button"
                          onClick={() => setSelectedTransaction(transaction)}
                          className="inline-flex min-h-9 min-w-[7.5rem] items-center justify-center whitespace-nowrap rounded-lg border border-border px-3 py-1.5 text-sm font-semibold text-primary transition hover:bg-background focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
                        >
                          View details
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="divide-y divide-border md:hidden">
            {history.results.map((transaction, index) => {
              const details =
                getPaymentHistoryTransactionDetails(transaction);
              const planRowClass = adminView
                ? getPaymentHistoryPlanRowClassName(transaction)
                : null;
              return (
                <button
                  type="button"
                  key={getTransactionKey(transaction, index)}
                  onClick={() => setSelectedTransaction(transaction)}
                  className={`block w-full px-4 py-4 text-left transition-colors ${
                    planRowClass || "hover:bg-background/50"
                  } focus-visible:outline focus-visible:outline-2 focus-visible:outline-inset focus-visible:outline-primary`}
                >
                  {adminView && (
                    <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-text-secondary">
                      {transaction.company_name}
                    </span>
                  )}
                  <span className="flex items-start justify-between gap-3">
                    <span className="min-w-0">
                      <span className="block text-sm font-semibold text-text">
                        {details.typeLabel}
                      </span>
                      {details.paymentTypeLabel &&
                        details.paymentTypeLabel !== details.typeLabel && (
                          <span className="mt-1 block text-xs text-text-secondary">
                            {details.paymentTypeLabel}
                          </span>
                        )}
                    </span>
                    <PaymentStatusBadge status={transaction.status} />
                  </span>
                  <span className="mt-3 flex items-center gap-2 text-xs text-text-secondary">
                    <CalendarDays aria-hidden="true" size={14} />
                    {details.formattedPaymentDate}
                  </span>
                  <span className="mt-2 block text-sm text-text-secondary">
                    {getPaymentHistoryPlanLabel(transaction) ||
                      "Plan details unavailable"}
                  </span>
                  <span className="mt-2 block text-sm font-semibold text-text">
                    {details.amountLabel}
                  </span>
                  {showHistoryDashboard && (
                    <>
                      <span className="mt-2 block text-xs text-text-secondary">
                        Payment method: Not recorded
                      </span>
                      <span className="mt-1 block text-xs text-text-secondary">
                        Transaction ID: #{transaction.payment_id}
                      </span>
                    </>
                  )}
                  <span className="mt-3 flex justify-end whitespace-nowrap text-xs font-semibold text-primary">
                    View details
                  </span>
                </button>
              );
            })}
          </div>
        </>
      )}

      {history && history.total_pages > 0 && (
        <footer className="flex flex-col gap-3 border-t border-border px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <p className="text-sm text-text-secondary">
            Page {history.current_page} of {history.total_pages}
            <span className="mx-1.5 text-border">·</span>
            {history.total_count}{" "}
            {history.total_count === 1 ? "transaction" : "transactions"}
          </p>
          <div className="flex items-center justify-between gap-2 sm:justify-end">
            <button
              type="button"
              onClick={() => changePage(history.current_page - 1)}
              disabled={loading || history.current_page <= 1}
              className="inline-flex min-h-10 items-center justify-center gap-1 rounded-lg border border-border px-3 py-2 text-sm font-semibold text-text transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-50"
            >
              <ChevronLeft aria-hidden="true" size={16} />
              Previous
            </button>
            <button
              type="button"
              onClick={() => changePage(history.current_page + 1)}
              disabled={
                loading || history.current_page >= history.total_pages
              }
              className="inline-flex min-h-10 items-center justify-center gap-1 rounded-lg border border-border px-3 py-2 text-sm font-semibold text-text transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-50"
            >
              Next
              <ChevronRight aria-hidden="true" size={16} />
            </button>
          </div>
        </footer>
      )}

      <PaymentDetailsDialog
        key={selectedTransaction?.payment_id || "no-selection"}
        transaction={selectedTransaction}
        onClose={closeDetails}
        requestInvoice={
          adminView
            ? downloadAdminSubscriptionInvoice
            : downloadCompanySubscriptionInvoice
        }
      />
    </section>
  );
}

export default CompanyPaymentHistory;

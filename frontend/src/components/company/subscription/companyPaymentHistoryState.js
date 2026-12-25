const CATEGORY_LABELS = {
  NEW_SUBSCRIPTION: "New subscription",
  RENEWAL: "Renewal",
  UPGRADE: "Upgrade",
  DOWNGRADE: "Downgrade",
  AI_CREDIT_PACK: "AI credit pack",
};

const STATUS_PRESENTATIONS = {
  PENDING: {
    label: "Pending",
    className: "bg-amber-50 text-amber-700",
  },
  SUCCESS: {
    label: "Success",
    className: "bg-success/10 text-success",
  },
  FAILED: {
    label: "Failed",
    className: "bg-error/10 text-error",
  },
  REFUNDED: {
    label: "Refunded",
    className: "bg-violet-50 text-violet-700",
  },
};

function getOptionalString(value) {
  return typeof value === "string" && value.trim()
    ? value.trim()
    : null;
}

function formatCodeLabel(value) {
  const cleanValue = getOptionalString(value);
  if (!cleanValue) {
    return "Transaction type unavailable";
  }

  return cleanValue
    .toLowerCase()
    .replace(/_/g, " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function isValidDate(value) {
  return (
    typeof value === "string" &&
    value.trim() !== "" &&
    Number.isFinite(Date.parse(value))
  );
}

export function normalizePaymentHistoryResponse(response) {
  const transactions = Array.isArray(response?.results)
    ? response.results
    : response?.transactions;
  const summary = response?.summary ?? null;
  const summaryIsValid =
    summary === null ||
    (summary &&
      Number.isSafeInteger(summary.today_transactions) &&
      summary.today_transactions >= 0 &&
      Number.isSafeInteger(summary.total_transactions) &&
      summary.total_transactions >= 0 &&
      Number.isSafeInteger(summary.successful_payments) &&
      summary.successful_payments >= 0 &&
      Number.isSafeInteger(summary.pending_failed_payments) &&
      summary.pending_failed_payments >= 0);
  const metadataIsValid =
    Number.isSafeInteger(response?.total_count) &&
    response.total_count >= 0 &&
    Number.isSafeInteger(response?.current_page) &&
    response.current_page >= 1 &&
    Number.isSafeInteger(response?.page_size) &&
    response.page_size >= 1 &&
    Number.isSafeInteger(response?.total_pages) &&
    response.total_pages >= 0;

  if (
    !Array.isArray(transactions) ||
    transactions.some(
      (transaction) =>
        !transaction ||
        typeof transaction !== "object" ||
        Array.isArray(transaction)
    ) ||
    !metadataIsValid ||
    !summaryIsValid
  ) {
    throw new Error("The payment history response was invalid.");
  }

  return {
    results: transactions,
    total_count: response.total_count,
    current_page: response.current_page,
    page_size: response.page_size,
    total_pages: response.total_pages,
    summary,
  };
}

export function getPaymentHistoryTypeLabel(transaction) {
  const category = getOptionalString(transaction?.transaction_category);
  if (category && CATEGORY_LABELS[category]) {
    return CATEGORY_LABELS[category];
  }

  return formatCodeLabel(
    category || getOptionalString(transaction?.payment_type)
  );
}

export function getPaymentHistoryPlanLabel(transaction) {
  const paymentType = getOptionalString(transaction?.payment_type);
  const category = getOptionalString(transaction?.transaction_category);
  if (paymentType === "AI_CREDIT_PACK" || category === "AI_CREDIT_PACK") {
    const packName = getOptionalString(transaction?.ai_credit_pack_name);
    const credits = Number(transaction?.ai_credit_credits);
    if (packName && Number.isSafeInteger(credits) && credits > 0) {
      return `${packName} - ${credits.toLocaleString()} credits`;
    }
    return packName;
  }

  const planName = getOptionalString(transaction?.plan_name);
  const sourcePlanName = getOptionalString(transaction?.source_plan_name);
  const targetPlanName = getOptionalString(transaction?.target_plan_name);

  if (sourcePlanName && targetPlanName) {
    return `${sourcePlanName} to ${targetPlanName}`;
  }
  return planName || targetPlanName || sourcePlanName || null;
}

export function getPaymentHistoryPlanRowClassName(transaction) {
  const planName = getOptionalString(
    transaction?.target_plan_name ||
      transaction?.plan_name ||
      transaction?.source_plan_name
  )?.toUpperCase();

  const planRowClasses = {
    STARTER: "bg-emerald-50/60 hover:bg-emerald-100/60",
    GROWTH: "bg-sky-50/60 hover:bg-sky-100/60",
  };
  return planRowClasses[planName] || null;
}

export function getPaymentHistoryStatusPresentation(status) {
  const normalizedStatus = getOptionalString(status)?.toUpperCase();
  return (
    STATUS_PRESENTATIONS[normalizedStatus] || {
      label: normalizedStatus
        ? formatCodeLabel(normalizedStatus)
        : "Status unavailable",
      className: "bg-gray-100 text-gray-600",
    }
  );
}

export function formatPaymentHistoryDate(value) {
  if (!isValidDate(value)) {
    return "Date unavailable";
  }

  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

export function formatPaymentHistoryAmount(amount, currency) {
  if (amount === null || amount === undefined || amount === "") {
    return null;
  }

  const numericAmount = Number(amount);
  if (!Number.isFinite(numericAmount)) {
    return null;
  }

  const currencyCode = getOptionalString(currency);
  if (!currencyCode) {
    return new Intl.NumberFormat(undefined, {
      maximumFractionDigits: 2,
    }).format(numericAmount);
  }

  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency: currencyCode,
    }).format(numericAmount);
  } catch {
    return `${currencyCode} ${amount}`;
  }
}

export function getPaymentHistoryTransactionDetails(transaction) {
  const paymentDate = [
    transaction?.paid_at,
    transaction?.created_at,
    transaction?.payment_date,
  ].find(isValidDate) || null;
  const amount = transaction?.amount ?? null;
  const currency = getOptionalString(transaction?.currency);

  return {
    typeLabel: getPaymentHistoryTypeLabel(transaction),
    paymentTypeLabel: getOptionalString(transaction?.payment_type)
      ? formatCodeLabel(transaction.payment_type)
      : null,
    planName: getOptionalString(transaction?.plan_name),
    sourcePlanName: getOptionalString(transaction?.source_plan_name),
    targetPlanName: getOptionalString(transaction?.target_plan_name),
    aiCreditPackName: getOptionalString(
      transaction?.ai_credit_pack_name
    ),
    aiCreditCredits:
      Number.isSafeInteger(Number(transaction?.ai_credit_credits)) &&
      Number(transaction?.ai_credit_credits) > 0
        ? Number(transaction.ai_credit_credits)
        : null,
    planLabel: getPaymentHistoryPlanLabel(transaction),
    amount,
    currency,
    amountLabel:
      formatPaymentHistoryAmount(amount, currency) || "Amount unavailable",
    status: getPaymentHistoryStatusPresentation(transaction?.status),
    paymentDate,
    formattedPaymentDate: formatPaymentHistoryDate(paymentDate),
    razorpayOrderId: getOptionalString(transaction?.razorpay_order_id),
    razorpayPaymentId: getOptionalString(transaction?.razorpay_payment_id),
  };
}

export function isPaymentInvoiceAvailable(transaction) {
  return transaction?.invoice_available === true;
}

export async function submitPaymentInvoiceDownload({
  transaction,
  inFlightRef,
  requestInvoice,
  saveInvoice,
  onStart,
  onError,
  onSettled,
}) {
  if (!isPaymentInvoiceAvailable(transaction) || inFlightRef.current) {
    return false;
  }

  inFlightRef.current = true;
  try {
    onStart?.();
    const invoiceFile = await requestInvoice(transaction.payment_id);
    await saveInvoice(invoiceFile);
    return true;
  } catch (error) {
    onError?.(error);
    return false;
  } finally {
    inFlightRef.current = false;
    onSettled?.();
  }
}

export function triggerInvoiceBlobDownload(
  { blob, filename },
  browser = globalThis
) {
  const objectUrl = browser.URL.createObjectURL(blob);
  let link;
  try {
    link = browser.document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    link.style.display = "none";
    browser.document.body.appendChild(link);
    link.click();
  } finally {
    try {
      link?.remove();
    } finally {
      const revokeObjectUrl = () =>
        browser.URL.revokeObjectURL(objectUrl);
      if (typeof browser.setTimeout === "function") {
        browser.setTimeout(revokeObjectUrl, 1000);
      } else {
        revokeObjectUrl();
      }
    }
  }
}

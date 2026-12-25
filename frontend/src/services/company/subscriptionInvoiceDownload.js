const getFilenameFromDisposition = (contentDisposition, paymentId) => {
  const disposition =
    typeof contentDisposition === "string" ? contentDisposition : "";
  const encodedFilename = disposition.match(
    /filename\*\s*=\s*(?:UTF-8'')?([^;]+)/i
  );
  const regularFilename = disposition.match(/filename\s*=\s*"?([^";]+)"?/i);
  let filename =
    encodedFilename?.[1] || regularFilename?.[1] || "";
  filename = filename.trim().replace(/^["']|["']$/g, "");

  if (encodedFilename && filename) {
    try {
      filename = decodeURIComponent(filename);
    } catch {
      filename = "";
    }
  }

  filename = filename
    .split(/[\\/]/)
    .pop()
    .split("")
    .filter((character) => {
      const characterCode = character.charCodeAt(0);
      return characterCode >= 32 && characterCode !== 127;
    })
    .join("")
    .trim();

  if (!filename) {
    return `subscription-invoice-${paymentId}.pdf`;
  }
  return /\.pdf$/i.test(filename) ? filename : `${filename}.pdf`;
};

const getErrorDetailFromBlob = async (data) => {
  if (!data || typeof data.text !== "function") {
    return null;
  }

  let text;
  try {
    text = await data.text();
  } catch {
    return null;
  }

  try {
    const payload = JSON.parse(text);
    const detail = payload?.detail;
    return typeof detail === "string" && detail.trim()
      ? detail.trim()
      : null;
  } catch {
    return null;
  }
};

export async function requestCompanySubscriptionInvoice(
  apiClient,
  paymentId,
  endpoint = `/company/subscriptions/payments/${paymentId}/invoice/`
) {
  if (!Number.isSafeInteger(paymentId) || paymentId < 1) {
    throw new Error("A valid payment ID is required to download an invoice.");
  }

  try {
    const response = await apiClient.get(
      endpoint,
      { responseType: "blob" }
    );
    if (typeof Blob === "undefined" || !(response.data instanceof Blob)) {
      throw new Error("The invoice download response was not a PDF file.");
    }
    return {
      blob: response.data,
      filename: getFilenameFromDisposition(
        response.headers?.["content-disposition"],
        paymentId
      ),
    };
  } catch (error) {
    const detail = await getErrorDetailFromBlob(error?.response?.data);
    if (detail) {
      throw new Error(detail, { cause: error });
    }

    if (error?.response?.status === 404) {
      throw new Error(
        "This invoice is unavailable or you do not have permission to download it.",
        { cause: error }
      );
    }

    throw new Error(
      "Invoice download failed. Please try again.",
      { cause: error }
    );
  }
}

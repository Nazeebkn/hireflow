import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  getPaymentHistoryPlanRowClassName,
  getPaymentHistoryStatusPresentation,
  getPaymentHistoryTransactionDetails,
  isPaymentInvoiceAvailable,
  normalizePaymentHistoryResponse,
  submitPaymentInvoiceDownload,
  triggerInvoiceBlobDownload,
} from "./companyPaymentHistoryState.js";

function makeResponse(resultsKey = "transactions") {
  return {
    [resultsKey]: [],
    total_count: 0,
    current_page: 1,
    page_size: 10,
    total_pages: 0,
  };
}

describe("company payment history state", () => {
  it("uses the light row shade for the transaction plan", () => {
    assert.equal(
      getPaymentHistoryPlanRowClassName({ plan_name: "STARTER" }),
      "bg-emerald-50/60 hover:bg-emerald-100/60"
    );
    assert.equal(
      getPaymentHistoryPlanRowClassName({ plan_name: "GROWTH" }),
      "bg-sky-50/60 hover:bg-sky-100/60"
    );
    assert.equal(
      getPaymentHistoryPlanRowClassName({
        source_plan_name: "STARTER",
        target_plan_name: "GROWTH",
      }),
      "bg-sky-50/60 hover:bg-sky-100/60"
    );
    assert.equal(
      getPaymentHistoryPlanRowClassName({ plan_name: "BUSINESS" }),
      null
    );
  });

  it("normalizes both supported transaction result keys and pagination metadata", () => {
    for (const key of ["transactions", "results"]) {
      const response = normalizePaymentHistoryResponse(makeResponse(key));
      assert.deepEqual(response.results, []);
      assert.equal(response.total_count, 0);
      assert.equal(response.current_page, 1);
      assert.equal(response.page_size, 10);
      assert.equal(response.total_pages, 0);
      assert.equal(response.summary, null);
    }
  });

  it("preserves validated admin transaction summary values", () => {
    const summary = {
      today_transactions: 3,
      total_transactions: 12,
      successful_payments: 8,
      pending_failed_payments: 2,
    };
    const response = normalizePaymentHistoryResponse({
      ...makeResponse(),
      summary,
    });

    assert.deepEqual(response.summary, summary);
    assert.throws(
      () =>
        normalizePaymentHistoryResponse({
          ...makeResponse(),
          summary: { ...summary, total_transactions: -1 },
        }),
      /response was invalid/
    );
  });

  it("rejects malformed result and pagination data", () => {
    assert.throws(
      () => normalizePaymentHistoryResponse({ ...makeResponse(), page_size: 0 }),
      /response was invalid/
    );
    assert.throws(
      () =>
        normalizePaymentHistoryResponse({
          ...makeResponse(),
          transactions: [null],
        }),
      /response was invalid/
    );
  });

  it("maps transaction detail fields and safely omits missing optional values", () => {
    const details = getPaymentHistoryTransactionDetails({
      payment_id: 23,
      transaction_category: "UPGRADE",
      payment_type: "SUBSCRIPTION_UPGRADE",
      plan_name: "GROWTH",
      source_plan_name: "STARTER",
      target_plan_name: "GROWTH",
      amount: "250.00",
      currency: "INR",
      status: "SUCCESS",
      paid_at: null,
      created_at: "2026-11-30T12:00:00Z",
      payment_date: "2026-11-29T12:00:00Z",
      razorpay_order_id: "",
      razorpay_payment_id: null,
    });

    assert.equal(details.typeLabel, "Upgrade");
    assert.equal(details.planLabel, "STARTER to GROWTH");
    assert.equal(details.amount, "250.00");
    assert.equal(details.currency, "INR");
    assert.equal(details.status.label, "Success");
    assert.equal(details.paymentDate, "2026-11-30T12:00:00Z");
    assert.equal(details.razorpayOrderId, null);
    assert.equal(details.razorpayPaymentId, null);
    assert.equal("payment_id" in details, false);
  });

  it("falls back to the backend payment_date when paid_at and created_at are absent", () => {
    const details = getPaymentHistoryTransactionDetails({
      payment_type: "SUBSCRIPTION",
      payment_date: "2026-11-30T12:00:00Z",
    });

    assert.equal(details.paymentDate, "2026-11-30T12:00:00Z");
    assert.equal(details.planLabel, null);
    assert.equal(details.amountLabel, "Amount unavailable");
    assert.equal(details.razorpayOrderId, null);
  });

  it("presents every supported payment status clearly", () => {
    const expectedLabels = {
      PENDING: "Pending",
      SUCCESS: "Success",
      FAILED: "Failed",
      REFUNDED: "Refunded",
    };

    for (const [status, label] of Object.entries(expectedLabels)) {
      assert.equal(
        getPaymentHistoryStatusPresentation(status).label,
        label
      );
    }
    assert.equal(
      getPaymentHistoryStatusPresentation(null).label,
      "Status unavailable"
    );
  });

  it("makes invoice availability depend only on an explicit true field", () => {
    assert.equal(isPaymentInvoiceAvailable({ invoice_available: true }), true);
    assert.equal(isPaymentInvoiceAvailable({ invoice_available: false }), false);
    assert.equal(isPaymentInvoiceAvailable({ status: "SUCCESS" }), false);
    assert.equal(isPaymentInvoiceAvailable({}), false);
  });

  it("does not request or start a download for unavailable invoices", async () => {
    const inFlightRef = { current: false };
    let requestCount = 0;
    let startCount = 0;

    for (const transaction of [
      { invoice_available: false, payment_id: 1 },
      { payment_id: 2 },
    ]) {
      const result = await submitPaymentInvoiceDownload({
        transaction,
        inFlightRef,
        requestInvoice: async () => {
          requestCount += 1;
        },
        saveInvoice: () => {},
        onStart: () => {
          startCount += 1;
        },
      });
      assert.equal(result, false);
    }

    assert.equal(requestCount, 0);
    assert.equal(startCount, 0);
    assert.equal(inFlightRef.current, false);
  });

  it("shows loading and prevents duplicate invoice requests until settled", async () => {
    const inFlightRef = { current: false };
    let resolveRequest;
    let requestCount = 0;
    let loading = false;
    let savedFile = null;
    let settledCount = 0;
    const invoiceFile = {
      blob: new Blob(["pdf"], { type: "application/pdf" }),
      filename: "HF-INV-2026-000001.pdf",
    };

    const firstRequest = submitPaymentInvoiceDownload({
      transaction: { payment_id: 31, invoice_available: true },
      inFlightRef,
      requestInvoice: () => {
        requestCount += 1;
        return new Promise((resolve) => {
          resolveRequest = resolve;
        });
      },
      saveInvoice: (file) => {
        savedFile = file;
      },
      onStart: () => {
        loading = true;
      },
      onSettled: () => {
        loading = false;
        settledCount += 1;
      },
    });

    assert.equal(loading, true);
    assert.equal(inFlightRef.current, true);
    assert.equal(
      await submitPaymentInvoiceDownload({
        transaction: { payment_id: 31, invoice_available: true },
        inFlightRef,
        requestInvoice: async () => {
          requestCount += 1;
          return invoiceFile;
        },
        saveInvoice: () => {},
      }),
      false
    );
    assert.equal(requestCount, 1);

    resolveRequest(invoiceFile);
    assert.equal(await firstRequest, true);
    assert.equal(savedFile, invoiceFile);
    assert.equal(loading, false);
    assert.equal(inFlightRef.current, false);
    assert.equal(settledCount, 1);
  });

  it("cleans up the temporary object URL after starting the download", () => {
    const events = [];
    const link = {
      style: {},
      click: () => events.push("click"),
      remove: () => events.push("remove"),
    };
    const browser = {
      URL: {
        createObjectURL: (blob) => {
          events.push(["create", blob]);
          return "blob:invoice";
        },
        revokeObjectURL: (url) => events.push(["revoke", url]),
      },
      document: {
        createElement: (tagName) => {
          events.push(["create-element", tagName]);
          return link;
        },
        body: {
          appendChild: (element) => {
            assert.equal(element, link);
            events.push("append");
          },
        },
      },
      setTimeout: (callback, delay) => {
        assert.equal(delay, 1000);
        callback();
      },
    };
    const blob = new Blob(["pdf"], { type: "application/pdf" });

    triggerInvoiceBlobDownload(
      { blob, filename: "HF-INV-2026-000001.pdf" },
      browser
    );

    assert.deepEqual(events, [
      ["create", blob],
      ["create-element", "a"],
      "append",
      "click",
      "remove",
      ["revoke", "blob:invoice"],
    ]);
  });
});

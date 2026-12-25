import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { requestCompanySubscriptionInvoice } from "./subscriptionInvoiceDownload.js";

describe("company subscription invoice download API", () => {
  it("requests a PDF blob and uses the invoice filename from the response", async () => {
    const blob = new Blob(["pdf"], { type: "application/pdf" });
    const calls = [];
    const apiClient = {
      get: async (...args) => {
        calls.push(args);
        return {
          data: blob,
          headers: {
            "content-disposition":
              "attachment; filename*=UTF-8''HF-INV-2026-000001.pdf",
          },
        };
      },
    };

    const result = await requestCompanySubscriptionInvoice(apiClient, 42);

    assert.deepEqual(calls, [
      [
        "/company/subscriptions/payments/42/invoice/",
        { responseType: "blob" },
      ],
    ]);
    assert.equal(result.blob, blob);
    assert.equal(result.filename, "HF-INV-2026-000001.pdf");
  });

  it("supports the admin invoice endpoint", async () => {
    const calls = [];
    const apiClient = {
      get: async (...args) => {
        calls.push(args);
        return {
          data: new Blob(["pdf"], { type: "application/pdf" }),
          headers: {},
        };
      },
    };

    await requestCompanySubscriptionInvoice(
      apiClient,
      42,
      "/admin/payments/42/invoice/"
    );

    assert.deepEqual(calls, [
      ["/admin/payments/42/invoice/", { responseType: "blob" }],
    ]);
  });

  it("uses a safe fallback filename when the response has no filename", async () => {
    const apiClient = {
      get: async () => ({
        data: new Blob(["pdf"], { type: "application/pdf" }),
        headers: {},
      }),
    };

    const result = await requestCompanySubscriptionInvoice(apiClient, 7);

    assert.equal(result.filename, "subscription-invoice-7.pdf");
  });

  it("surfaces the backend error detail from a blob response", async () => {
    const apiClient = {
      get: async () => {
        const error = new Error("Request failed");
        error.response = {
          status: 404,
          data: new Blob(
            [JSON.stringify({ detail: "The invoice is not available." })],
            { type: "application/json" }
          ),
        };
        throw error;
      },
    };

    await assert.rejects(
      requestCompanySubscriptionInvoice(apiClient, 15),
      { message: "The invoice is not available." }
    );
  });

  it("reports a useful unavailable message for a detail-less 404", async () => {
    const apiClient = {
      get: async () => {
        const error = new Error("Request failed");
        error.response = { status: 404, data: new Blob([]) };
        throw error;
      },
    };

    await assert.rejects(
      requestCompanySubscriptionInvoice(apiClient, 15),
      /unavailable or you do not have permission/
    );
  });

  it("rejects invalid payment IDs without sending a request", async () => {
    let requestCount = 0;
    const apiClient = {
      get: async () => {
        requestCount += 1;
      },
    };

    await assert.rejects(
      requestCompanySubscriptionInvoice(apiClient, 0),
      /valid payment ID/
    );
    assert.equal(requestCount, 0);
  });
});

import assert from "node:assert/strict";
import test from "node:test";
import { proposalPdfTitle, startProposalPdfLoad } from "./proposal-pdf.ts";

test("proposalPdfTitle formats a clean dialog heading", () => {
  assert.equal(proposalPdfTitle(), "Proposal PDF");
  assert.equal(proposalPdfTitle("   "), "Proposal PDF");
  assert.equal(proposalPdfTitle("Coast Music Festival"), "Coast Music Festival — Proposal PDF");
});

test("startProposalPdfLoad delivers the blob URL and revokes it once on cleanup", async () => {
  const ready = [];
  const revoked = [];
  let errors = 0;

  const cleanup = startProposalPdfLoad("req-1", {
    load: async (id) => `blob:pdf-${id}`,
    revoke: (url) => revoked.push(url),
    onReady: (url) => ready.push(url),
    onError: () => {
      errors += 1;
    },
  });

  await new Promise((resolve) => setTimeout(resolve, 0));

  assert.deepEqual(ready, ["blob:pdf-req-1"]);
  assert.equal(errors, 0);
  assert.deepEqual(revoked, []);

  cleanup();
  cleanup();
  assert.deepEqual(revoked, ["blob:pdf-req-1"]);
});

test("startProposalPdfLoad revokes a late blob URL when cancelled before load finishes", async () => {
  let resolveLoad;
  const ready = [];
  const revoked = [];

  const cleanup = startProposalPdfLoad("req-2", {
    load: () =>
      new Promise((resolve) => {
        resolveLoad = resolve;
      }),
    revoke: (url) => revoked.push(url),
    onReady: (url) => ready.push(url),
    onError: () => {
      assert.fail("should not report an error");
    },
  });

  cleanup();
  resolveLoad("blob:pdf-late");
  await new Promise((resolve) => setTimeout(resolve, 0));

  assert.deepEqual(ready, []);
  assert.deepEqual(revoked, ["blob:pdf-late"]);
});

test("startProposalPdfLoad reports errors only while active", async () => {
  let errors = 0;

  startProposalPdfLoad("req-3", {
    load: async () => {
      throw new Error("failed");
    },
    revoke: () => {
      assert.fail("nothing to revoke");
    },
    onReady: () => {
      assert.fail("should not resolve");
    },
    onError: () => {
      errors += 1;
    },
  });

  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(errors, 1);

  let cancelledErrors = 0;
  let rejectLoad;
  const cleanup = startProposalPdfLoad("req-4", {
    load: () =>
      new Promise((_resolve, reject) => {
        rejectLoad = reject;
      }),
    revoke: () => {
      assert.fail("nothing to revoke");
    },
    onReady: () => {
      assert.fail("should not resolve");
    },
    onError: () => {
      cancelledErrors += 1;
    },
  });

  cleanup();
  rejectLoad(new Error("late failure"));
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(cancelledErrors, 0);
});

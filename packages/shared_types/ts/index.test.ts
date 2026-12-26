import { describe, expectTypeOf, it } from "vitest";
import type {
  DocumentSourceType,
  DocumentStatus,
  OrgPlan,
  OrgStatus,
  Problem,
} from "./index";

describe("shared types", () => {
  it("DocumentStatus union is exhaustive", () => {
    expectTypeOf<DocumentStatus>().toEqualTypeOf<
      | "pending_upload"
      | "queued"
      | "parsing"
      | "ocr"
      | "chunking"
      | "embedding"
      | "indexing"
      | "ready"
      | "failed"
      | "quarantined"
    >();
  });

  it("DocumentSourceType includes the 6 v1 sources", () => {
    expectTypeOf<DocumentSourceType>().toEqualTypeOf<
      "local" | "github" | "drive" | "jira" | "slack" | "confluence"
    >();
  });

  it("OrgPlan includes 5 tiers", () => {
    expectTypeOf<OrgPlan>().toEqualTypeOf<
      "free" | "pro" | "team" | "business" | "enterprise"
    >();
  });

  it("OrgStatus is a 3-state enum", () => {
    expectTypeOf<OrgStatus>().toEqualTypeOf<"active" | "suspended" | "deleted">();
  });

  it("Problem is a structural type", () => {
    const p: Problem = {
      type: "x",
      title: "t",
      status: 400,
      code: "x",
    };
    expect(p.status).toBe(400);
  });
});
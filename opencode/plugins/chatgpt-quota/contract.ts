import { Rpc } from "@opencode/plugin/rpc"

// Keep this contract in sync with the prebuilt GUI entry.
export const Quota = Rpc.define({
  id: "chatgpt-quota",
  methods: { read: {
    input: { type: "object", properties: {}, additionalProperties: false },
    output: {
      type: "object",
      properties: {
        status: { type: "string" }, message: { type: "string" }, plan: { type: "string" },
        updatedAt: { type: "number" },
        account: { type: "string" }, source: { type: "string" },
        windows: { type: "array", items: {
          type: "object",
          properties: {
            label: { type: "string" }, remaining: { type: "number" },
            resetAt: { type: ["number", "null"] },
          },
          required: ["label", "remaining", "resetAt"], additionalProperties: false,
        } },
      },
      required: ["status", "message", "plan", "windows", "updatedAt"],
      additionalProperties: false,
    },
    errors: {},
  }, 
  readDeepSeek: {
    input: { type: "object", properties: {}, additionalProperties: false },
    output: { type: "object", properties: {
      status: { type: "string" }, message: { type: "string" }, updatedAt: { type: "number" },
      balances: { type: "array", items: {
        type: "object", properties: {
          currency: { type: "string" }, total: { type: "string" },
        }, required: ["currency", "total"], additionalProperties: false,
      } },
    }, required: ["status", "message", "balances", "updatedAt"], additionalProperties: false },
    errors: {},
  },
  begin: {
    input: { type: "object", properties: {}, additionalProperties: false },
    output: { type: "object", properties: {
      status: { type: "string" }, url: { type: "string" }, message: { type: "string" },
    }, required: ["status", "url", "message"], additionalProperties: false },
    errors: {},
  },
  authStatus: {
    input: { type: "object", properties: {}, additionalProperties: false },
    output: { type: "object", properties: {
      status: { type: "string" }, message: { type: "string" },
    }, required: ["status", "message"], additionalProperties: false },
    errors: {},
  },
  cancel: {
    input: { type: "object", properties: {}, additionalProperties: false },
    output: { type: "object", properties: {
      status: { type: "string" }, message: { type: "string" },
    }, required: ["status", "message"], additionalProperties: false },
    errors: {},
  } },
  events: {},
})

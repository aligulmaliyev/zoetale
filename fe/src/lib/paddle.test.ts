import { afterEach, describe, expect, it, vi } from "vitest";

import type { CheckoutStartRead } from "@/lib/api-client";

import { openPaddleCheckout, paddleLocale } from "./paddle";

const START: CheckoutStartRead = {
  session_id: "cs1",
  kind: "paddle_overlay",
  url: "http://localhost/app/billing/checkout/cs1",
  client_token: "test_client_token",
  environment: "sandbox",
  price_id: "pri_creator_month",
  custom_data: { checkout_session_id: "cs1", user_id: "u1" },
  discount_id: "dsc_founding",
  customer_email: "ada@example.com",
};

function stubPaddle(isInitialized = false) {
  const paddle = {
    Initialized: isInitialized,
    Environment: { set: vi.fn() },
    Initialize: vi.fn(),
    Checkout: { open: vi.fn() },
  };
  vi.stubGlobal("Paddle", paddle);
  return paddle;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("paddleLocale (M52)", () => {
  it("keeps a locale Paddle's checkout speaks and sends Azerbaijani in English", () => {
    expect(paddleLocale("en")).toBe("en");
    expect(paddleLocale("tr")).toBe("tr");
    expect(paddleLocale("az")).toBe("en");
  });
});

describe("openPaddleCheckout (M52)", () => {
  it("opens the overlay with our discount, the account's email, and no codes of Paddle's own", async () => {
    const paddle = stubPaddle();

    await openPaddleCheckout(START, "az");

    expect(paddle.Environment.set).toHaveBeenCalledWith("sandbox");
    expect(paddle.Initialize).toHaveBeenCalledWith({ token: "test_client_token" });
    expect(paddle.Checkout.open).toHaveBeenCalledWith({
      items: [{ priceId: "pri_creator_month", quantity: 1 }],
      customData: { checkout_session_id: "cs1", user_id: "u1" },
      customer: { email: "ada@example.com" },
      discountId: "dsc_founding",
      settings: {
        successUrl: "http://localhost/app/billing/checkout/cs1",
        locale: "en",
        showAddDiscounts: false,
        allowDiscountRemoval: false,
      },
    });
  });

  it("initializes Paddle.js once per page", async () => {
    const paddle = stubPaddle(true);

    await openPaddleCheckout({ ...START, discount_id: null, customer_email: null }, "en");

    expect(paddle.Initialize).not.toHaveBeenCalled();
    const [options] = paddle.Checkout.open.mock.calls[0] as [Record<string, unknown>];
    expect(options).not.toHaveProperty("discountId");
    expect(options).not.toHaveProperty("customer");
  });
});

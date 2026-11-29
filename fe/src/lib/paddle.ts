import type { CheckoutStartRead } from "@/lib/api-client";
import { routes } from "@/lib/routes";

/**
 * M42: Paddle's overlay checkout (Paddle.js v2, loaded from Paddle's CDN only when a Paddle
 * checkout starts; no package). Paddle sends the result to our webhook; the checkout page
 * polls our own session until it is completed or failed.
 */
const PADDLE_JS_URL = "https://cdn.paddle.com/paddle/v2/paddle.js";

interface PaddleGlobal {
  /** M52: true once `Initialize` ran; a second `Initialize` on the page throws. */
  Initialized?: boolean;
  Environment: { set: (environment: string) => void };
  Initialize: (options: { token: string }) => void;
  Checkout: {
    open: (options: {
      items: { priceId: string; quantity: number }[];
      customData: Record<string, string>;
      customer?: { email: string };
      discountId?: string;
      settings: {
        successUrl: string;
        locale?: string;
        showAddDiscounts?: boolean;
        allowDiscountRemoval?: boolean;
      };
    }) => void;
  };
}

/** M52: Paddle's checkout locales (Paddle.js docs, 2026-11-25). Azerbaijani is not one of
 * them, so an Azerbaijani interface gets the checkout in English. */
const PADDLE_LOCALES = new Set([
  "ar",
  "zh-Hans",
  "zh-TW",
  "da",
  "nl",
  "en",
  "fr",
  "de",
  "it",
  "ja",
  "ko",
  "no",
  "pl",
  "pt",
  "pt-BR",
  "tr",
  "ru",
  "es",
  "sv",
]);

export function paddleLocale(locale: string): string {
  return PADDLE_LOCALES.has(locale) ? locale : "en";
}

declare global {
  interface Window {
    Paddle?: PaddleGlobal;
  }
}

let loading: Promise<PaddleGlobal> | null = null;

function loadPaddle(): Promise<PaddleGlobal> {
  if (window.Paddle) {
    return Promise.resolve(window.Paddle);
  }
  loading ??= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = PADDLE_JS_URL;
    script.async = true;
    script.onload = () =>
      window.Paddle ? resolve(window.Paddle) : reject(new Error("Paddle.js did not load"));
    script.onerror = () => {
      loading = null;
      reject(new Error("Paddle.js could not be loaded"));
    };
    document.head.append(script);
  });
  return loading;
}

/** Opens Paddle's overlay for a checkout the server started; after paying, Paddle sends the
 * browser to our checkout page, which waits for the webhook. */
export async function openPaddleCheckout(start: CheckoutStartRead, locale: string): Promise<void> {
  if (!start.client_token || !start.price_id) {
    throw new Error("The checkout is missing Paddle's client token or price.");
  }
  const paddle = await loadPaddle();
  if (!paddle.Initialized) {
    if (start.environment === "sandbox") {
      paddle.Environment.set("sandbox");
    }
    paddle.Initialize({ token: start.client_token });
  }
  paddle.Checkout.open({
    items: [{ priceId: start.price_id, quantity: 1 }],
    customData: start.custom_data,
    ...(start.customer_email ? { customer: { email: start.customer_email } } : {}),
    ...(start.discount_id ? { discountId: start.discount_id } : {}),
    settings: {
      // M46: the server names the return page (the studio's checkout page, under /app).
      successUrl:
        start.url ?? new URL(routes.checkout(start.session_id), window.location.origin).href,
      locale: paddleLocale(locale),
      // M52: promo codes are typed on our page and checked by our rules; Paddle's own
      // "Add discount" would take codes past them, and our discount stays applied.
      showAddDiscounts: false,
      allowDiscountRemoval: false,
    },
  });
}

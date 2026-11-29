import type {
  RegenerateReasonCode,
  AudioTag,
  CastLook,
  ClipIssueCode,
  CharacterView,
  ContentStatus,
  CostKind,
  ImageIssueCode,
  IssueSeverity,
  InvalidationRead,
  InvalidationReason,
  JobType,
  ProjectStage,
  SceneShot,
  TtsProviderName,
  VoiceReplacementReason,
} from "@/lib/api-client";
import type { NotifiedJobType } from "@/lib/notifications";
import type { ReuseInput } from "@/lib/version-reuse";

/** One section of a public legal page: paragraphs, then an optional list. */
export interface LegalSection {
  title: string;
  paragraphs: string[];
  items?: string[];
}

/**
 * The English catalogue: every user-facing string of the interface. Every other locale
 * (`az.ts`, ...) is a `Messages` object of the same shape, so a missing or extra key is a
 * type error.
 */
export const en = {
  /** The catalogue's language (M41: whether a server sentence may be shown as is). */
  localeCode: "en" as "en" | "az",
  app: {
    name: "Zoetale",
    /** M40 §E: the public name in titles, social previews, and the manifest. */
    siteName: "Zoetale AI",
    description:
      "An AI video studio: it writes the scenes, draws them with a consistent cast, gives them voices, animates every shot, and renders a finished video. You approve every step.",
    tagline: "Stories that come alive.",
    /** M48: the release the site runs (`NEXT_PUBLIC_APP_VERSION`). */
    version: (version: string) => `Version ${version}`,
  },
  landing: {
    nav: {
      label: "Page sections",
      menu: "Menu",
      product: "Product",
      how: "How it works",
      tryIt: "Try it",
      pricing: "Pricing",
      faq: "FAQ",
    },
    requestAccess: "Request access",
    openStudio: "Open studio",
    open: {
      startFree: "Start free",
      eyebrow: "Open beta",
      heroNote: "Free to sign up with Google. Every paid step shows its price before it runs.",
      ctaIntro:
        "Sign in with Google and make your first video today. Every paid step shows its price before it runs.",
      faqAnswer:
        "Yes. Zoetale is in an open beta: anyone 18 or older can sign up with a Google account and start right away.",
      footerNote: "Zoetale is in an open beta.",
      draftNote: "Open beta: paid plans are coming soon, and prices may change before launch.",
      unavailable: "Prices are not published yet. You can start free today.",
      giftLabel: "Launch gift",
      giftLine: (credits: number, max: number, remaining: number) =>
        `${credits} free credits for the first ${max} creators — ${remaining} left`,
    },
    hero: {
      eyebrow: "Closed beta",
      intro:
        "Zoetale turns a topic or your own script into a finished short video: it writes the scenes, draws them with the same cast every time, gives them voices, and animates every shot. You approve each step.",
      watch: "See how it works",
      note: "Invite-only while in beta. Every paid step shows its price before it runs.",
      visualLabel:
        "A miniature of the studio making an example, step by step, with frames made in Zoetale",
    },
    stages: {
      label: "The five stages",
      script: "Script",
      storyboard: "Storyboard",
      voice: "Voice",
      animation: "Animation",
      render: "Render",
    },
    how: {
      eyebrow: "How it works",
      title: "Five stages. You approve each one.",
      intro:
        "Each stage makes one thing, shows it to you, and waits. Edit it, make it again, or approve it and move on.",
      gate: "You approve",
      shotAlt: (stage: string) => `The studio at the ${stage} stage`,
      steps: {
        script:
          "From a topic, a link, or your own words: the scenes, what each one says, and what it shows.",
        storyboard: "One image per scene, with your characters drawn the same way in every one.",
        voice: "Natural voices in your language: one for the narrator and one for each character.",
        animation:
          "Every shot comes to life, and in dialogue the lips follow the voice. You see the price first.",
        render: "One finished MP4 with subtitles and music, in 16:9 or 9:16.",
      },
    },
    features: {
      eyebrow: "Product",
      title: "What makes it different",
      intro:
        "Built for stories with characters, made step by step, with nothing paid behind your back.",
      items: {
        cast: {
          title: "The same characters in every scene",
          body: "Design a character once, from a description or one to three photos. Its front, side, and back views go with every image, so it looks the same each time.",
        },
        lipSync: {
          title: "Real lip-sync, for one or several speakers",
          body: "In dialogue the lips follow the approved voice, for up to four characters in one shot, each with its own voice.",
        },
        voices: {
          title: "Natural voices, or your own script",
          body: "Gemini and ElevenLabs voices for the narrator and every character. Start from a topic or a link, or keep your own words exactly as written.",
        },
        series: {
          title: "Series with a recurring cast",
          body: "A show keeps its look, its world, and its characters. Every episode inherits them, and finished episodes never change behind your back.",
        },
        languages: {
          title: "30+ languages, Azerbaijani included",
          body: "Scripts, voices, and subtitles in your audience's language, with a pronunciation list for names and words a voice gets wrong.",
        },
        control: {
          title: "You approve every step and see every price",
          body: "Each stage waits for your approval, and every paid step shows its price in credits before it runs.",
        },
      },
    },
    illustrated: "Made with Zoetale",
    mockup: {
      renderReady: "Render ready",
      voice: "Voice",
      scene: "Scene 1",
    },
    demo: {
      eyebrow: "Try it",
      title: "Pick an idea and watch it come alive.",
      intro:
        "A preview of the five steps, with storyboard frames made in Zoetale. Nothing is generated here and nothing is sent.",
      ideaLabel: "Choose an idea",
      make: "Make it",
      making: "Making…",
      again: "Make it again",
      label: "Made with Zoetale: sign up to make your own",
      waiting: "Press “Make it” to see the five steps.",
      progress: (stage: string) => `Now: ${stage}`,
      done: "Ready to render",
      ending:
        "Your own idea, your own cast, real voices and real animation: that is what you make in the studio.",
    },
    ideas: {
      lamb: {
        kind: "Story",
        title: "The lamb who wanted to fly",
        lines: [
          "On a quiet hill, under a big golden moon, a little lamb held the string of an orange kite.",
          "She looked up at it and whispered, “One day, I will fly too.”",
          "The night wind lifted the kite higher and higher, almost to the moon.",
          "And the hills grew still and soft, as the little lamb fell asleep, dreaming of the sky.",
        ],
      },
      cafe: {
        kind: "Ad",
        title: "A corner café's autumn menu",
        lines: [
          "Autumn has come to the corner café.",
          "Warm light, falling leaves, and a table waiting just for you.",
          "This week, try our new pumpkin spice latte, made fresh every morning.",
          "The corner café. Your cozy place this autumn.",
        ],
      },
      water: {
        kind: "Lesson",
        title: "Where does rain come from?",
        lines: [
          "The sun warms the sea, and tiny drops of water rise into the sky as vapour.",
          "High above, the vapour cools and gathers into clouds.",
          "When the clouds grow heavy, the water falls back down as rain on the mountains.",
          "Rivers carry it back to the sea, and the journey starts all over again.",
        ],
      },
      lighthouse: {
        kind: "Series episode",
        title: "The lighthouse friends",
        lines: [
          "Every night, Lala and Toma climbed the cliff to watch the old lighthouse.",
          "“Look,” said Toma, “a little boat is lost out there.”",
          "The lighthouse beam swept across the dark sea and found it.",
          "The boat turned for home, and the two friends cheered under the stars.",
        ],
      },
    },
    useCases: {
      eyebrow: "Use cases",
      title: "Who makes videos with it",
      items: {
        creators: {
          title: "Creators",
          body: "A channel posts a short history story every week: one series, the same narrator and cast, a new episode from a two-line synopsis.",
        },
        business: {
          title: "Small businesses",
          body: "A café turns its seasonal menu into a 20-second vertical ad, with its own mascot and a voice that suits it.",
        },
        educators: {
          title: "Educators",
          body: "A teacher explains the water cycle in six scenes, with a narrator and pictures that match each sentence, in the class's language.",
        },
        families: {
          title: "Families",
          body: "A parent makes a bedtime story starring a favourite toy, drawn from three photos, with a voice for every character.",
        },
      },
    },
    pricing: {
      eyebrow: "Pricing",
      title: "Plans and credits",
      intro:
        "One credit balance pays for everything: script, images, voices, animation, and music.",
      intervalLabel: "Billing period",
      monthly: "Monthly",
      yearly: "Yearly",
      save: (percent: number) => `Save ${percent}%`,
      perMonth: "/ month",
      perYear: "/ year",
      creditsMonthly: "every month",
      creditsOnce: "to start",
      minutes: (minutes: number) => `≈ ${minutes} min of finished video`,
      closedBeta: "Closed beta — request access",
      getStarted: "Get started",
      draftNote: "Closed beta: prices may change before launch.",
      availableSoon: "Available soon",
      taxNote: "Prices in USD. Taxes may be added at checkout depending on your country.",
      unavailable:
        "Prices are not published yet. Request access and we will tell you when they are.",
      fullPricing: "See full pricing",
      packs: {
        title: "Credit packs",
        intro: "Need more? Packs add credits that never expire.",
      },
      compare: {
        title: "Compare plans",
        feature: "Included",
        yes: "Yes",
        no: "No",
        none: "—",
        gigabytes: (amount: number) => `${amount} GB`,
        rows: {
          monthly_credits: "Credits every month",
          one_time_credits: "Credits to start",
          storage_quota_bytes: "Storage",
          max_render_resolution: "Video quality",
          job_concurrency: "Jobs at once",
          video_concurrency: "Clips at once",
          priority: "Priority in the queue",
          end_card: "Without the Zoetale end card",
        },
      },
    },
    faq: {
      eyebrow: "FAQ",
      title: "Questions people ask",
      items: {
        credits: {
          question: "What are credits, and how many does a video take?",
          answer:
            "Credits are how you pay in Zoetale: one balance for the script, images, voices, animation, and music. Every button shows its price in credits before anything runs. How many a video takes depends on its length, its scenes, and what you make again; each plan shows about how many minutes of finished video its credits make.",
        },
        privacy: {
          question: "What happens to my photos and voices?",
          answer:
            "They stay in your account and are used only for your videos. Location and camera details are removed from every photo. No other user can open your projects, characters, or voices. Upload a photo of a person only with their permission; photos of children are not allowed.",
        },
        languages: {
          question: "Which languages can I use?",
          answer:
            "Scripts, voices, and subtitles in more than 30 languages, Azerbaijani, English, Turkish, and Russian among them. Each voice has a sample to hear before you choose it.",
        },
        commercial: {
          question: "Can I use the videos commercially?",
          answer:
            "Yes: you may publish what you make, ads included, within the terms of use. Say that it is AI-generated wherever the law or the platform asks, and wherever viewers could take it for real footage.",
        },
        beta: {
          question: "Can anyone sign up?",
          answer:
            "Not yet. Zoetale is invite-only while it is in beta. Request access and we will email you when there is a place.",
        },
      },
    },
    cta: {
      eyebrow: "Closed beta",
      title: "Make your first story come alive.",
      intro:
        "Tell us who you are and what you want to make. We read every request and invite people in small groups.",
    },
    access: {
      eyebrow: "Closed beta",
      title: "Request access",
      intro:
        "Tell us who you are and what you want to make. We read every request and invite people in small groups.",
      name: "Name",
      email: "Email",
      wants: "What do you want to make?",
      wantsHint:
        "A few words are enough: a series for children, ads for a café, history explainers.",
      company: "Company (optional)",
      honeypot: "Leave this field empty",
      submit: "Request access",
      sending: "Sending…",
      done: "Thanks. We read every request and will email you when there is a place.",
      privacyNote: "We use these details only to answer your request.",
      privacyLink: "Privacy Policy",
      errors: {
        name: "Enter your name.",
        email: "Enter a valid email address.",
        wants: "Tell us in a few words what you want to make.",
        company: "Shorten the company name.",
        rateLimited: "Too many requests from this connection. Try again later.",
        generic: "The request could not be sent. Try again in a moment.",
      },
    },
    footer: {
      label: "Site",
      product: "Product",
      company: "Company",
      legal: "Legal",
      follow: "Follow",
      contact: "Contact",
      networks: {
        instagram: "Instagram",
        linkedin: "LinkedIn",
      },
      socialName: (network: string) => `${network} · Zoetale AI`,
      preferences: "Language and theme",
      note: "Zoetale is in a closed beta.",
    },
    pricingPage: {
      title: "Pricing",
      description:
        "Zoetale plans and credit packs: one credit balance pays for the script, images, voices, animation, and music of your videos.",
    },
  },
  legal: {
    updated: "Last updated: 25 November 2026",
    contents: "On this page",
    operator:
      "Zoetale is operated by <Operator name>, <legal form>, <city, country>. Contact: support@example.com.",
    contactEmail: "support@example.com",
    pages: {
      terms: {
        title: "Terms of Service",
        description:
          "The terms for using Zoetale, an AI video studio in open beta: accounts, your content, AI-generated content, and paid features.",
        sections: [
          {
            title: "About these terms",
            paragraphs: [
              "These terms apply when you use Zoetale, an online studio that makes videos with AI. By signing in you accept them.",
              "Zoetale is in an open beta: sign-up is open, and features may change, pause, or stop while we build it.",
            ],
          },
          {
            title: "Your account",
            paragraphs: [
              "You sign in with a Google account and must be 18 or older. Keep your account to yourself; you are responsible for what is done with it.",
              "We may suspend or close an account that breaks these terms or the Acceptable Use Policy.",
            ],
          },
          {
            title: "Your content",
            paragraphs: [
              "You keep the rights you have in what you bring (topics, scripts, photos, music) and in the videos you make, as far as the law and the AI providers' terms allow.",
              "You allow us to store and process your content only to run Zoetale for you. You are responsible for having the rights to everything you upload.",
            ],
          },
          {
            title: "AI-generated content",
            paragraphs: [
              "Scripts, images, voices, clips, sounds, and music made in Zoetale are generated by AI models. They can be wrong, differ from what you asked for, or resemble existing work.",
              "Check everything before you publish it. Say that it is AI-generated wherever the law or the platform requires it, and wherever viewers could take it for real footage of real people.",
            ],
          },
          {
            title: "Photos of people",
            paragraphs: [
              "Upload a photo of a person only with their explicit permission to use their likeness; you confirm it on every upload, for every person in the photo. Photos of children are not allowed.",
            ],
          },
          {
            title: "Paid features",
            paragraphs: [
              "Zoetale sells monthly or yearly plans and credit packs. Every generation is paid in credits, and every paid step shows its price in credits before it runs. Payments, taxes, and invoices are handled by our reseller (merchant of record), whose terms apply to the purchase.",
              "A plan renews until you cancel it; it then stays until the end of the period you paid for. This month's credits end with the month; credits from packs do not expire while your account exists. Gift credits (from a gift or a gift code) are free: they last like credits from packs and are never refunded. Credits, gift credits included, have no cash value and cannot be transferred. If a subscription payment for a plan is refunded, the unused credits of the billing period it paid for are removed from your balance; credits already used are not refunded, and credits from packs and gifts are not affected.",
              "Zoetale uses AI models from Google (Gemini) and ElevenLabs. Your use must also follow their prohibited-use policies: the Google Generative AI Prohibited Use Policy and the ElevenLabs Prohibited Use Policy.",
            ],
          },
          {
            title: "Availability",
            paragraphs: [
              "Zoetale is provided as it is during the beta, without a promise that it will always be available or free of errors. Keep your own copies of the videos you want to keep.",
              "As far as the law allows, we are not liable for indirect losses or for losses caused by AI output you chose to publish.",
            ],
          },
          {
            title: "Ending your use",
            paragraphs: [
              "You can delete your account at any time on the Account page; your projects and files are deleted with it.",
            ],
          },
          {
            title: "Changes and contact",
            paragraphs: [
              "We will tell signed-in users about important changes to these terms. Questions: support@example.com.",
            ],
          },
        ] as LegalSection[],
      },
      privacy: {
        title: "Privacy Policy",
        description:
          "What Zoetale collects, why, who processes it, where it is stored, and how to delete it.",
        sections: [
          {
            title: "Who we are",
            paragraphs: [
              "Zoetale is an AI video studio in open beta. For anything about your data, write to support@example.com.",
            ],
          },
          {
            title: "What we collect",
            paragraphs: ["Only what the studio needs to work:"],
            items: [
              "Your Google account's name, email address, and picture, used to sign you in.",
              "Your confirmation that you are 18 or older, and the terms you acknowledged.",
              "A one-way keyed code made from the network address your account was created from, used to limit sign-ups (the address itself is not stored).",
              "What you make and upload: topics, scripts, characters, photos, images, voices, clips, music, and finished videos.",
              "Your plan, credit history, and payments (the reseller keeps your payment details; we never see your card).",
              "A record of paid generations and their cost, and technical logs that help us fix problems.",
              "Requests for access: name, email address, what you want to make, company, and a one-way code made from your network address to stop abuse.",
            ],
          },
          {
            title: "Photos of people",
            paragraphs: [
              "Location, camera, and other hidden details are removed from every photo before it is stored. With each upload we record when you confirmed that every person in it agreed to the use of their likeness.",
            ],
          },
          {
            title: "How we use it",
            paragraphs: [
              "To run the studio for you: write, draw, voice, animate, and render your videos, keep your projects, and show you what you spent. We do not sell your data and do not use it for advertising.",
            ],
          },
          {
            title: "Emails we send",
            paragraphs: [
              "We email you about your account (a welcome, and a confirmation when it is deleted), about your work in the studio (a video or an export is ready, clips are paused for credits, credits came back after a failure on our side), and about your credits (credits were added, unused credits were removed after a refund, your balance is running low).",
              "Account emails always reach you. You can turn studio and credits emails off on the Account page, under Emails, or with the unsubscribe link at the bottom of each of those emails.",
              "Resend delivers our emails: it receives your email address and the content of each email.",
            ],
          },
          {
            title: "Who processes it",
            paragraphs: ["Each step sends a provider only what that step needs:"],
            items: [
              "Google: sign-in, and the Gemini API for scripts, images, voices, and music (paid by Zoetale; Google does not use paid-tier inputs and outputs to improve its products).",
              "Our reseller (merchant of record) for payments, taxes, and invoices.",
              "ElevenLabs: voices and sound effects.",
              "RunPod: the GPUs that animate clips.",
              "Cloudflare R2: storage that passes files to RunPod for a few minutes, deleted after use.",
              "Resend: delivers our emails.",
            ],
          },
          {
            title: "Where it is stored",
            paragraphs: [
              "Your account and files are stored in the European Union (to be confirmed when the service is deployed). Providers may process data in other countries under their own safeguards.",
            ],
          },
          {
            title: "How long we keep it",
            paragraphs: [
              "As long as your account exists. Temporary files are deleted after use, and downloadable ZIP exports after 24 hours.",
              "When an account is deleted, its credit history and payment records are kept for accounting, without your name or email address.",
            ],
          },
          {
            title: "Your rights",
            paragraphs: [
              "You can ask for a copy of your data, correct it, or delete it. Deleting your account on the Account page deletes your projects, series, characters, and files, ends every session, and ends your plan at the end of its period. You may also complain to your data protection authority.",
            ],
          },
          {
            title: "Cookies",
            paragraphs: [
              "Only the cookies the studio needs: your session, a security token, and your language, theme, and density. No tracking or advertising cookies.",
            ],
          },
        ] as LegalSection[],
      },
      refunds: {
        title: "Refund Policy",
        description: "How refunds work for Zoetale plans and credit packs.",
        sections: [
          {
            title: "Who refunds",
            paragraphs: [
              "Plans and credit packs are sold through our reseller (merchant of record), Paddle.com. Paddle.com takes the payment, issues the invoice, and handles refunds under its own refund policy and the law of your country.",
            ],
          },
          {
            title: "Plans",
            paragraphs: [
              "You can cancel a plan at any time on the Plan & billing page; it stays until the end of the period you paid for, and is not renewed. Write to us within 14 days of a first payment if the studio did not work for you, and we will ask the reseller to refund it.",
              "When a subscription payment is refunded, the unused credits of the billing period it paid for are removed from your balance (for a partial refund, the same share of them). Credits already used are not refunded, and credits from packs and gifts are not affected.",
            ],
          },
          {
            title: "Credits",
            paragraphs: [
              "Credits used for generations are not refunded. A generation that fails, or that you cancel before it starts, returns its credits. Unused credits from a pack bought in the last 14 days can be refunded on request; the refund removes them from your balance.",
              "Gift credits are free: they last like credits from packs, are never refunded, and have no cash value.",
              "Questions: support@example.com.",
            ],
          },
        ] as LegalSection[],
      },
      acceptableUse: {
        title: "Acceptable Use Policy",
        description:
          "What may not be made or uploaded with Zoetale: deceptive impersonation, sexual content, real people without consent, minors' likeness, and more.",
        sections: [
          {
            title: "What this covers",
            paragraphs: [
              "This policy applies to everything you make, upload, or publish with Zoetale.",
            ],
          },
          {
            title: "Not allowed",
            paragraphs: ["Do not use Zoetale to make or upload:"],
            items: [
              "Deceptive impersonation: content that shows a real person saying or doing something they did not, in a way that could mislead.",
              "Sexual content of any kind.",
              "Content about real people without their consent.",
              "A real person's photo or likeness without their explicit consent. Every upload of a photo that can show a person asks you to confirm that every person in it agreed to the use of their likeness.",
              "The likeness of minors: no photos of children and no characters based on real children.",
              "Hate, harassment, threats, or content that encourages violence or self-harm.",
              "Scams, fraud, or false information meant to cause harm.",
              "Music, characters, logos, or other work you have no right to use.",
            ],
          },
          {
            title: "Using the service fairly",
            paragraphs: [
              "Do not try to break, overload, or get around the studio's limits or its credits, and do not use another person's account.",
              "Follow the prohibited-use policies of the AI providers Zoetale uses: the Google Generative AI Prohibited Use Policy and the ElevenLabs Prohibited Use Policy.",
            ],
          },
          {
            title: "Say that it is AI",
            paragraphs: [
              "When you publish, say that the video is AI-generated wherever viewers could take it for real footage, and wherever the law or the platform asks.",
            ],
          },
          {
            title: "What happens if this is broken",
            paragraphs: [
              "We may remove content and suspend or close accounts. To report misuse, write to support@example.com.",
            ],
          },
        ] as LegalSection[],
      },
      contact: {
        title: "Contact",
        description: "How to reach the Zoetale team: questions, your data, and reports of misuse.",
        intro: "Questions about Zoetale, your data, or a report of misuse: write to us.",
        emailLabel: "Email",
        reply: "We usually reply within a few working days.",
        dataRequests:
          "For a copy of your data, or to delete it, write from your account's email address. You can also delete your account yourself on the Account page.",
      },
    },
  },
  auth: {
    appName: "Zoetale",
    signInTitle: "Sign in",
    signInIntro: "Sign in with the Google account you were invited with.",
    signInIntroOpen: "Sign in, or make your account, with Google.",
    inviteOnly: "Access is invite-only. Use the Google account your invitation was sent to.",
    welcome: "Welcome to Zoetale",
    continueGoogle: "Continue with Google",
    continueApple: "Continue with Apple",
    continueEmail: "Continue with email",
    lastUsed: "Last used",
    soon: "Soon",
    appleSoon: "Apple sign-in is coming soon",
    emailSoon: "Email sign-in is coming soon",
    or: "or",
    consent: {
      before: "By continuing, you agree to our ",
      terms: "Terms of Service",
      middle: " and acknowledge our ",
      privacy: "Privacy Policy",
      after: ".",
    },
    developmentLabel: "Development",
    googleUnavailable: "Google sign-in is not configured on this server.",
    devTitle: "Development sign-in",
    devHint: "Only in development: sign in with an allowed email, without Google.",
    email: "Email",
    devSubmit: "Sign in",
    signingIn: "Signing in…",
    errors: {
      not_allowed:
        "This email is not on the list of people who may use the studio yet. Ask for an invitation.",
      unverified: "Your Google email address is not verified.",
      disabled: "This account is disabled.",
      deleting: "This account is being deleted.",
      other_account: "This email is already linked to another Google account.",
      google_failed: "Google sign-in did not complete. Please try again.",
      unavailable: "Google sign-in is not available right now.",
      forbidden: "You cannot sign in.",
      invite_invalid: "This invite code has been used or has expired. Ask for a new one.",
      rate_limited:
        "Too many new accounts were made from this network in the last hour. Try again later.",
    } as Record<string, string>,
    inviteReady: "You have an invite. Sign in with the email you want to use the studio with.",
    ageTitle: "Confirm your age",
    ageIntro: "The studio uses the Gemini API, whose terms require every user to be 18 or older.",
    ageCheckbox: "I am 18 or older.",
    ageSubmit: "Continue",
    loading: "Checking your session…",
    signOut: "Sign out",
    signOutEverywhere: "Sign out of all devices",
    signOutEverywhereHint: "Ends every session of this account, on every device.",
    account: "Account",
    openMenu: "Open navigation menu",
    closeMenu: "Close navigation menu",
  },
  quota: {
    network:
      "Gemini or the file storage could not be reached, even after several tries, so nothing was made or charged. Check your internet connection, then try again.",
    body: (time: string) =>
      `Google's limit for Zoetale was reached, so nothing was made and no credits were used. A per-minute limit clears within minutes; the daily limit resets at midnight Pacific time, ${time} your time.`,
    highDemand:
      "Google's video model is overloaded right now. This is temporary, and the failed part made no video. Try again in a few minutes.",
    billing:
      "Zoetale's Gemini balance ran out for a moment, so nothing was made and no credits were used. We have been told; try again later.",
  },
  account: {
    title: "Account",
    emails: {
      title: "Emails",
      intro:
        "Account emails (a welcome, a deleted account) always reach you. Choose which of the others you get.",
      studio: "Studio emails",
      studioHint:
        "A video or an export is ready, clips are paused for credits, or credits came back after a failure on our side.",
      credits: "Credits emails",
      creditsHint:
        "Credits were added to your balance, unused credits were removed after a refund, or your balance is running low.",
      saved: "Email settings saved.",
    },
    voiceSamples: {
      title: "Voice samples",
      intro:
        "The samples you play while choosing voices are kept so they play at once next time. Deleting them frees space; a sample is made again (a small paid call) the next time you play it.",
      none: "No voice samples are stored.",
      delete: (size: string) => `Delete voice samples (${size})`,
      confirmTitle: "Delete the voice samples?",
      confirmBody: "Every stored voice sample is deleted. This cannot be undone.",
      deleted: "Voice samples deleted.",
    },
    deletion: {
      title: "Delete account",
      intro:
        "Deletes all your series, episodes, projects, and files at once, signs you out everywhere, and ends your plan at the end of its period. Credits are not refunded. This cannot be undone.",
      label: "Type your email address to confirm",
      submit: "Delete my account",
      confirmTitle: "Delete your account?",
      confirmBody: "Everything you made is deleted now. This cannot be undone.",
      confirm: "Delete everything",
    },
  },
  unsubscribe: {
    title: "Unsubscribe",
    checking: "Checking your link…",
    studioTitle: "Stop Studio emails?",
    studioBody:
      "You will no longer get an email when a video or an export is ready, when clips are paused for credits, or when credits come back after a failure on our side.",
    creditsTitle: "Stop Credits emails?",
    creditsBody:
      "You will no longer get an email when credits are added to your balance or when your balance is running low.",
    confirm: "Unsubscribe",
    confirming: "Unsubscribing…",
    studioDone: "Studio emails are off",
    creditsDone: "Credits emails are off",
    doneBody:
      "Account emails still reach you. You can turn these back on any time in your email settings.",
    settings: "Email settings",
    invalidTitle: "This link does not work",
    invalidBody:
      "It may be incomplete or changed. You can choose your emails in your email settings instead.",
    expiredTitle: "This link has expired",
    expiredBody: "You can choose your emails in your email settings instead.",
  },
  gifts: {
    offerTitle: "A gift for you",
    offerFirst: (max: number, remaining: number) =>
      `You are one of the first ${max} creators: ${remaining} gifts left.`,
    accept: "Accept",
    accepting: "Adding…",
    later: "Later",
    addedTitle: "Credits added",
    addedBody: (minutes: number) => `That is about ${minutes} min of finished video.`,
    addedBodySeconds: (seconds: number) => `That is about ${seconds} s of finished video.`,
    allTakenTitle: "All gifts have been taken",
    allTakenBody:
      "Thanks for coming. If you have a gift code, you can redeem it on Plan & billing.",
    close: "Close",
    redeem: "Redeem a gift code",
    redeemIntro: "Enter the code you were given. Its credits never expire.",
    code: "Gift code",
    submit: "Redeem",
    redeeming: "Redeeming…",
    cardTitle: "Have a gift code?",
    cardBody: "Redeem it here: its credits are added to your balance and never expire.",
  },
  credits: {
    count: (number: string, value: number) =>
      value === 1 ? `${number} credit` : `${number} credits`,
    approximately: (text: string) => `about ${text}`,
    loading: "Loading credits…",
    chipTitle: "Credits",
    panelTitle: "Your credits",
    available: "Available now",
    monthly: "This month's credits",
    lasting: "Lasting",
    held: "Held by running work",
    unlimited: "Unlimited",
    minutes: (minutes: number) => `≈ ${minutes} min of video`,
    plan: (name: string) => `Plan: ${name}`,
    planAndBilling: "Plan & billing",
    insufficient: {
      title: "Not enough credits",
      needed: "This needs",
      available: "Available now",
      body: "Buy a credit pack, or move to a plan with more credits each month. Nothing was started or charged.",
      buyCredits: "Buy credits",
      changePlan: "Change plan",
      bodyNoPurchase:
        "Paid plans and credit packs are coming soon. Until then, a gift code adds credits. Nothing was started or charged.",
      comingSoon: "Paid plans are coming soon",
    },
  },
  billing: {
    title: "Plan & billing",
    intro:
      "Everything you make is paid in credits. Your plan adds credits every month; credit packs add credits that last.",
    manage: "Manage plan",
    currentPlan: "Current plan",
    freeIntro: "You are on the free plan. Choose a plan for more credits every month.",
    renewsOn: (date: string) => `Renews on ${date}.`,
    endsOn: (date: string) => `Ends on ${date}; you keep its credits until then.`,
    changesOn: (plan: string, date: string) => `Changes to “${plan}” on ${date}.`,
    pastDue: (date: string) =>
      date
        ? `The last payment failed. Update your payment method by ${date} to keep the plan.`
        : "The last payment failed. Update your payment method to keep the plan.",
    canceled: "Canceled.",
    states: {
      active: "Active",
      changing: "Changing",
      ending: "Ending",
      past_due: "Payment failed",
      canceled: "Canceled",
    },
    monthlyNote:
      "This month's credits are used first and end with the month; lasting credits stay.",
    resume: "Keep my plan",
    resumed: "Your plan continues.",
    cancel: "Cancel plan",
    cancelTitle: "Cancel your plan?",
    cancelBody: (date: string) =>
      `The plan stays until ${date}, with its credits. After that you are on the free plan; lasting credits stay.`,
    cancelConfirm: "Cancel plan",
    canceledNotice: "Your plan ends at the end of this period.",
    portal: "Payment method and invoices",
    plansTitle: "Plans",
    interval: "Billing period",
    monthly: "Monthly",
    yearly: "Yearly",
    save: (percent: number) => `save ${percent} %`,
    current: "Current",
    perMonth: "a month",
    perYear: "a year",
    notSoldThisWay: "Not sold for this period.",
    comingSoon: "Coming soon",
    everyMonth: "every month",
    resolution: (resolution: string) => `Videos up to ${resolution}`,
    priority: "Priority in the queue",
    noEndCard: "No Zoetale end card",
    choose: "Choose plan",
    switchTo: "Switch to this plan",
    changedNow: "Your plan changed.",
    changedLater: "Your plan changes at the end of this period.",
    keepPlan: "Keep this plan",
    keptPlan: "You keep your plan; the change is off.",
    plansNote:
      "Prices include tax where it applies. Payments are handled by our reseller, who issues the invoices.",
    packsTitle: "Buy credits",
    packsIntro: "Credit packs never expire and are used after this month's credits.",
    couponTitle: "Promo code",
    couponLabel: "Code",
    couponHint: "Applies to the plan or pack you choose above. The checkout shows the new price.",
    buy: "Buy",
    paymentsTitle: "Payments",
    noPayments: "No payments yet.",
    date: "Date",
    item: "Item",
    amount: "Amount",
    status: "Status",
    invoice: "Invoice",
    planPayment: (plan: string) => `Plan: ${plan}`,
    transactionStates: {
      completed: "Paid",
      failed: "Failed",
      refunded: "Refunded",
      partially_refunded: "Partly refunded",
    },
    historyTitle: "Credit history",
    noHistory: "No credit changes yet.",
    entryKinds: {
      grant_monthly: "Monthly credits",
      grant_once: "Welcome credits",
      purchase: "Credit pack",
      admin_grant: "Added by Zoetale",
      admin_deduct: "Removed by Zoetale",
      reservation: "Held for a job",
      reservation_release: "Hold released",
      charge: "Used",
      refund: "Refunded",
      expire: "Expired",
      gift: "Gift",
    },
    checkout: {
      title: "Checkout",
      waiting: "Waiting for the payment to be confirmed…",
      completed: "Payment received. Your credits are ready.",
      failed: "The payment did not go through. Nothing was charged.",
      notFound: "This checkout does not exist.",
      back: "Back to Plan & billing",
      fakeTitle: "Test checkout",
      fakeIntro:
        "This server uses the test payment provider: nothing is charged. Choose what happens.",
      fakeSucceed: "Pay (succeeds)",
      fakeDecline: "Card declined",
      fakeVerify: "Needs verification",
      plan: (name: string) => `Plan: ${name}`,
      pack: "Credit pack",
      price: (price: string) => `Price: ${price}`,
      listPrice: (price: string) => `Before the promo code: ${price}`,
    },
  },
  deletion: {
    counting: "Counting the space it frees…",
    frees: (size: string) => `Frees ${size}.`,
    cannotDelete: "Can't be deleted now",
    select: (name: string) => `Select “${name}”`,
    selectAll: "Select all",
    selected: (count: number) => `${count} selected`,
    deleteSelected: "Delete selected",
    clearSelection: "Clear selection",
    tooMany: (max: number) => `At most ${max} can be deleted at once.`,
    bulkTitle: (count: number) => (count === 1 ? "Delete 1 item?" : `Delete ${count} items?`),
    bulkIntro:
      "Everything inside them goes too: scenes, media, and every version. This cannot be undone.",
    bulkTotal: (size: string) => `Frees ${size} in all.`,
    bulkConfirm: (count: number) => `Delete ${count}`,
    nothingToDelete: "None of these can be deleted now.",
    item: (name: string, size: string) => `${name} · ${size}`,
    resultDeleted: (count: number, size: string) => `Deleted: ${count} · freed ${size}.`,
    resultSkipped: "Not deleted",
    skippedItem: (name: string, reason: string) => `${name}: ${reason}`,
  },
  storage: {
    title: "Storage",
    label: "Storage used",
    used: (used: string, limit: string) => `${used} of ${limit} used`,
    percent: (percent: number) => `Used: ${percent}%`,
    counted: (date: string) => `Counted ${date}`,
    notCounted: "Not counted yet",
    stale: "Recounting soon.",
    full: "Your storage is full: uploads and new generations are refused until you free up space.",
  },
  cleanup: {
    title: "Free up space",
    link: "Free up space",
    intro:
      "Old versions you no longer need, by project and series. Deleting them frees space; nothing you use is touched.",
    kept: "Always kept: every current version, the newest earlier version of work in progress (so you can go back to it), and anything a finished video, compilation, or other version still uses.",
    backToAccount: "Account",
    empty: "Nothing to clean up: every old version is still needed.",
    selectAll: "Select every old version",
    selectGroup: (title: string) => `Select all in “${title}”`,
    selectVersion: (label: string) => `Select ${label}`,
    versionCount: (count: number) => (count === 1 ? "1 old version" : `${count} old versions`),
    total: (size: string) => `${size} can be freed`,
    selected: (count: number, size: string) => `Selected: ${count} · ${size}`,
    deleteSelected: "Delete selected",
    confirmTitle: "Delete the old versions?",
    confirmBody: (count: number, size: string) =>
      `${count} old versions are deleted for good, freeing ${size}. This cannot be undone.`,
    confirm: "Delete",
    done: (count: number, size: string) => `Deleted ${count} old versions and freed ${size}.`,
    skipped: (count: number) => `Kept ${count}: they became needed while you were choosing.`,
    made: (date: string) => `Made ${date}`,
    ownerTypes: { project: "Project", series: "Series" },
    labels: {
      scene: (scene: number) => `Scene ${scene}`,
      line: (line: number, scene: number) => `Line ${line} of scene ${scene}`,
      image: (version: number) => `image v${version}`,
      endFrame: (version: number) => `end frame v${version}`,
      audio: (version: number) => `audio v${version}`,
      clip: (version: number) => `clip v${version}`,
      render: (version: number) => `Final video v${version}`,
      compilation: (title: string, version: number) => `Compilation “${title}” v${version}`,
      design: (view: string, version: number) => `${view} v${version}`,
      views: {
        main: "Main design",
        three_quarter: "Three-quarter view",
        side: "Side view",
        back: "Back view",
      },
      unknown: (version: number) => `Version ${version}`,
    },
  },
  common: {
    cancel: "Cancel",
    delete: "Delete",
    save: "Save",
    saving: "Saving…",
    discard: "Discard",
    dismiss: "Dismiss",
    retry: "Try again",
    starting: "Starting…",
    skipToContent: "Skip to content",
    primaryNavigation: "Primary navigation",
    notifications: "Notifications",
    goToStage: (stage: string) => `Go to ${stage}`,
    close: "Close",
    moreInfo: "More information",
  },
  pronunciations: {
    title: "Pronunciation",
    intro:
      "Words the voice should say differently, such as names. Each word is spoken as you write it on the right.",
    hardSoundNote:
      "Gemini voices may say a hard K or G in a name softly (Kama as “Kəma”), and respelling does not help. ElevenLabs' Turkish voices say them right.",
    word: "Word",
    say: "Say it as",
    wordLabel: (index: number) => `Word ${index}`,
    sayLabel: (index: number) => `Pronunciation of word ${index}`,
    add: "Add a word",
    remove: (word: string) => (word === "" ? "Remove this word" : `Remove “${word}”`),
    empty: "No words yet.",
    count: (count: number, max: number) => `Words: ${count} / ${max}`,
    save: "Save the list",
    problem: {
      empty: (index: number) => `Word ${index}: fill in both the word and how to say it.`,
      tooLong: (index: number) =>
        `Word ${index}: a word is at most 60 characters, its pronunciation at most 120.`,
      duplicate: (word: string) => `“${word}” is in the list twice.`,
      tooMany: "The list holds at most 50 words.",
    },
    changedHint: "Speech that says a changed word goes back to draft.",
  },
  narratorDialog: {
    button: "Narrator",
    title: "Narrator",
    intro:
      "The voice, its delivery, and the words it says differently. Changes apply to the whole project.",
  },

  generation: {
    title: "Generation activity",
    activeCount: (count: number) => `Active jobs: ${count}`,
    inProgress: "In progress",
    leavePage: "You can leave this page; the work continues in the background.",
    queued: "Waiting to start…",
    progressLabel: (job: string) => `${job} progress`,
    status: {
      queued: "Queued",
      running: "Running",
      succeeded: "Completed",
      failed: "Failed",
    },
    jobTypes: {
      generate_script: "Writing script",
      generate_image: "Generating storyboard images",
      generate_audio: "Generating voiceover",
      render_video: "Rendering video",
      generate_character_design: "Designing character",
      generate_line_audio: "Generating dialogue audio",
      preview_voice: "Previewing voice",
      design_voice: "Designing voice",
      draft_character: "Drafting character",
      suggest_voices: "Finding voice suggestions",
      generate_motion_prompts: "Writing motion prompts",
      generate_clip: "Generating animation clips",
      export_series_zip: "Preparing ZIP export",
      render_compilation: "Rendering compilation",
      restore_ambience: "Restoring clip ambience",
      generate_ambience: "Generating a clip's sound",
      import_music: "Importing music",
      generate_music: "Generating music",
      rewrite_scene: "Rewriting a scene",
      sample_voice: "Making a voice sample",
      make_camera_clip: "Making a camera clip",
      trim_clip: "Cutting the clean part",
      import_clip: "Importing your video",
      render_short: "Cutting a short",
      write_publish_kit: "Writing the publish kit",
      generate_thumbnail: "Drawing a thumbnail",
      dub_project: "Making a copy in another language",
      detect_character_regions: "Finding the characters in a picture",
      review_scene_image: "Checking a picture",
      review_audio: "Checking speech",
      review_clip: "Checking a clip",
      describe_character_photos: "Describing a character from photos",
      describe_character_design: "Describing a character from its main design",
      import_character_photo: "Making a design from a photo",
    } satisfies Record<JobType, string>,
  },
  timeline: {
    title: "Timeline preview",
    intro: "Review the scene order and play each available clip before rendering.",
    scenesLabel: "Scenes in timeline",
    selectScene: (number: number) => `Select scene ${number}`,
    duration: (value: string) => `Duration: ${value}`,
    noClip: "No animation clip yet",
    noMedia: "No media yet",
  },
  errors: {
    notFound: "This item no longer exists. It may have been deleted.",
    storageFull: (used: string, limit: string) =>
      `You are using ${used} of your ${limit}. Free up space, then try again.`,
    engineNotAllowed:
      "AI video, lip-sync, ElevenLabs voices, and generated sounds are paid by the platform and not open to your account yet.",
    budgetExceeded: (estimate: string, remaining: string, limit: string) =>
      `This would cost about ${estimate} credits, but only ${remaining} of the series' ${limit}-credit limit is left.`,
    insufficientCredits: (needed: string, available: string) =>
      `This needs ${needed} credits; ${available} are available.`,
  },
  platform: {
    engineNames: { gemini: "Gemini", elevenlabs: "ElevenLabs", runpod: "RunPod" } as Record<
      string,
      string
    >,
    maintenanceTitle: "Maintenance",
    maintenanceDefault:
      "Zoetale is read-only for a short while. You can look around; changes wait until we're back.",
    enginePaused: (engine: string) => `Paused: ${engine}`,
    enginePausedHint: "New work for it can't start; queued work waits and starts when it is back.",
    engineDisabledBody: (engine: string, reason: string) =>
      `Paused: ${engine}. ${reason} Work already queued waits and starts when it is back.`,
    announcementsLabel: "Announcements",
  },
  errorStates: {
    kinds: {
      offline: {
        title: "You're offline",
        body: "Check your connection. We'll keep trying.",
      },
      unreachable: {
        title: "Can't reach Zoetale",
        body: "Check your connection. We'll keep trying.",
      },
      server: {
        title: "Something went wrong on our side",
        body: "It's not you. Try again; if it keeps happening, send us the error ID.",
      },
      unavailable: {
        title: "Zoetale is busy or restarting",
        body: "It should be back in a moment. We'll try again by ourselves.",
      },
      not_found: {
        title: "This page doesn't exist or isn't yours",
        body: "It may have been deleted, or the link is wrong.",
      },
      session: {
        title: "Your session has ended",
        body: "Sign in again to continue.",
      },
      forbidden: {
        title: "You can't do this",
        body: "Your account isn't allowed to do this.",
      },
      conflict: {
        title: "This action isn't possible right now",
        body: "Something else is in progress or has changed. Refresh and try again.",
      },
      validation: {
        title: "Check the form",
        body: "Some values are invalid. Check the form and try again.",
      },
      rate_limited: {
        title: "Too many requests",
        body: "Wait a little, then try again.",
      },
      too_large: {
        title: "The file is too large",
        body: "Choose a smaller file and try again.",
      },
      insufficient_credits: {
        title: "Not enough credits",
        body: "You don't have enough credits for this. Buy credits or change your plan.",
      },
      engine_not_configured: {
        title: "Not set up on this server",
        body: "This engine is not set up on this server yet.",
      },
      budget_exceeded: {
        title: "Over the series' spending limit",
        body: "This would go over the series' spending limit.",
      },
      engine_not_allowed: {
        title: "Not available for your account",
        body: "AI video, lip-sync, ElevenLabs voices, and generated sounds are paid by the platform and not open to your account yet.",
      },
      storage_quota_exceeded: {
        title: "Storage full",
        body: "Your storage is full. Free up space, then try again.",
      },
      storage_full: {
        title: "Storage is full for now",
        body: "New work that saves files is paused while we make room. Your work so far is safe. Try again in a few minutes.",
      },
      cost_changed: {
        title: "The price changed",
        body: "The price changed since the estimate was shown. Check the new estimate and try again.",
      },
      maintenance: {
        title: "Maintenance in progress",
        body: "Zoetale is read-only for a short while. Your work is safe; nothing was changed. Try again in a few minutes.",
      },
      feature_disabled: {
        title: "Not available right now",
        body: "This feature is switched off for your account at the moment.",
      },
      engine_disabled: {
        title: "Paused for now",
        body: "This engine is paused right now. Work already queued waits and starts when it is back.",
      },
      coupon_invalid: {
        title: "This code can't be used",
        body: "The promo code is unknown, expired, used up, or not for this purchase.",
      },
      billing_unavailable: {
        title: "Payments are coming soon",
        body: "Plans and credit packs can't be bought yet. A gift code still adds credits.",
      },
      billing_provider: {
        title: "The payment provider did not go through",
        body: "Paddle refused the request or could not be reached. Nothing was charged or changed; try again in a moment.",
      },
      gift_invalid: {
        title: "Unknown gift code",
        body: "Check the code and try again: letters, numbers, and dashes.",
      },
      gift_expired: {
        title: "This gift is not open",
        body: "The gift has ended, has not started yet, or is paused.",
      },
      gift_used: {
        title: "Already used",
        body: "This gift has already been added to your account.",
      },
      gift_all_taken: {
        title: "All gifts have been taken",
        body: "Every place of this gift has gone.",
      },
      gemini_billing: {
        title: "Generation is paused",
        body: "Google refused the request because Zoetale's prepaid balance is empty. No credits were used; try again later.",
      },
      unknown: {
        title: "Something went wrong",
        body: "Try again in a moment.",
      },
    } as Record<
      | "offline"
      | "unreachable"
      | "server"
      | "unavailable"
      | "not_found"
      | "session"
      | "forbidden"
      | "conflict"
      | "validation"
      | "rate_limited"
      | "too_large"
      | "insufficient_credits"
      | "engine_not_configured"
      | "budget_exceeded"
      | "engine_not_allowed"
      | "storage_quota_exceeded"
      | "storage_full"
      | "cost_changed"
      | "gemini_billing"
      | "maintenance"
      | "feature_disabled"
      | "engine_disabled"
      | "coupon_invalid"
      | "billing_unavailable"
      | "billing_provider"
      | "gift_invalid"
      | "gift_expired"
      | "gift_used"
      | "gift_all_taken"
      | "unknown",
      { title: string; body: string }
    >,
    unreachableDevelopment: "Is the backend running on :8000?",
    tryAgain: "Try again",
    trying: "Trying…",
    retry: "Retry",
    goHome: "Go to Home",
    signIn: "Sign in",
    openBilling: "Open Plan & billing",
    freeUpSpace: "Free up space",
    retryingIn: (seconds: number) => `Retrying in ${seconds} s`,
    errorId: "Error ID",
    copyId: "Copy the error ID",
    copied: "Copied",
    serverText: "Details (English)",
    devDetails: "Details",
    endpoint: "Endpoint",
    status: "Status",
    code: "Code",
  },
  connection: {
    lost: "Connection lost. Reconnecting…",
    offline: "You're offline. We'll reconnect when the connection is back.",
    backOnline: "Back online",
  },
  filePicker: {
    chooseOne: "Choose a file",
    chooseMany: "Choose files",
    noneOne: "No file chosen",
    noneMany: "No files chosen",
    remove: (name: string) => `Remove ${name}`,
  },
  health: {
    checking: "Checking backend…",
    unreachable: "Backend unreachable",
    ffmpegMissing: "Backend online · ffmpeg missing",
    ready: "Backend online · ffmpeg ready",
  },
  approval: {
    approvePending: (count: number) =>
      count === 1 ? "Approve the 1 waiting" : `Approve all ${count} waiting`,
    approvingPending: "Approving…",
    approvedPending: (count: number) =>
      count === 1 ? "1 item approved." : `${count} items approved.`,
    summary: (approved: number, total: number) => `${approved} of ${total} approved`,
    hint: "Approve every scene to continue.",
  },
  stage: {
    script: "Script",
    storyboard: "Storyboard",
    voiceover: "Voiceover",
    animation: "Animation",
    render: "Render",
    completed: "Completed",
  } satisfies Record<ProjectStage, string>,
  status: {
    draft: "Draft",
    generating: "Generating",
    pending_approval: "Needs review",
    approved: "Approved",
    failed: "Failed",
  } satisfies Record<ContentStatus, string>,
  projectList: {
    title: "Projects",
    intro: "Narrated videos: one topic, one narrator, five stages you approve one by one.",
    newProject: "New project",
    empty: "No projects yet. Create one to turn a topic into a narrated video.",
    emptyTitle: "Create your first video",
    emptyBody: "Start with a topic and turn it into a finished video.",
    sceneCount: (count: number) => (count === 1 ? "1 scene" : `${count} scenes`),
    deleteLabel: (title: string) => `Delete project “${title}”`,
    deleteTitle: "Delete this project?",
    deleteBody: (title: string) =>
      `“${title}” and all of its images, audio, and videos will be deleted. This can't be undone.`,
    watchVideo: "Watch video",
    cartoon: "Episode",
    reviewCount: (count: number) => (count === 1 ? "1 to review" : `${count} to review`),
    sameSettings: "Same settings",
    sameSettingsLabel: (title: string) => `New project with the settings of “${title}”`,
    viewAll: "View all",
  },
  newProject: {
    title: "New project",
    back: "All projects",
    fields: {
      title: "Title",
      topic: "Topic",
      topicHint: "What should the video be about?",
      language: "Narration language",
      voice: "Voice",
      narrationStyle: "Narration style",
      narrationStyleHint:
        "Optional. How the voice speaks, e.g. “calm documentary narrator, medium pace”.",
      aspectRatio: "Aspect ratio",
      targetDuration: "Target duration (seconds)",
      targetDurationHint: "Guides how many scenes the script has (about 5 seconds per scene).",
      stylePrompt: "Visual style",
      stylePromptHint: "Optional. Applied to every image, e.g. “soft watercolor, warm light”.",
    },
    aspectRatios: {
      "16:9": "16:9 · Landscape",
      "9:16": "9:16 · Portrait",
    },
    voicesLoading: "Loading voices…",
    voicesEmpty: "No voices for this language.",
    providersError: "Couldn't check whether Gemini TTS is available.",
    voicesError: "Couldn't load voices.",
    voicePlaceholder: "Choose a voice",
    submit: "Create project",
    submitting: "Creating…",
    fromTemplate: (title: string) =>
      `Settings copied from “${title}”. Give the new video its own title and topic.`,
    validation: {
      titleRequired: "Enter a title.",
      titleTooLong: "Keep the title under 200 characters.",
      topicRequired: "Enter a topic.",
      topicTooLong: "Keep the topic under 2000 characters.",
      voiceRequired: "Choose a voice.",
      durationRange: (min: number, max: number) =>
        `Enter a whole number of seconds between ${min} and ${max}.`,
      styleTooLong: "Keep the style under 2000 characters.",
      narrationStyleTooLong: (max: number) => `Keep the narration style under ${max} characters.`,
    },
  },
  languages: {
    "en-US": "English (US)",
    "en-GB": "English (UK)",
    "az-AZ": "Azerbaijani",
    "tr-TR": "Turkish",
    "ru-RU": "Russian",
    "de-DE": "German",
    "fr-FR": "French",
    "es-ES": "Spanish",
  },
  project: {
    allProjects: "All projects",
    stepperLabel: "Pipeline stages",
    stageLocked: "Locked until the previous stage is approved",
    unsavedConfirm: "You have unsaved scene edits. Leave this page and lose them?",
  },
  script: {
    heading: "Script",
    intro: "Review each scene's narration and image prompt. Edit, reorder, and approve them.",
    emptyTitle: "No script yet",
    emptyBody: "Generate a script from the topic, or add scenes by hand.",
    generate: "Generate script",
    regenerate: "Regenerate script",
    regenerateTitle: "Regenerate the whole script?",
    regenerateBody: "Every scene will be replaced, including any unsaved edits.",
    generatingTitle: "Writing the script…",
    generatingBody: "This usually takes a few seconds. You can stay on this page.",
    jobFailed: (reason: string | null) =>
      reason ? `Script generation failed: ${reason}` : "Script generation failed.",
    approveAll: "Approve all",
    approvingAll: "Approving…",
    continue: "Continue to storyboard",
    continuing: "Continuing…",
    continueNeedsReview: "Your saved edits need review before continuing.",
    pastStage: (stage: string) =>
      `This project is at the ${stage} stage. Editing a narration moves that scene back to review.`,
    sceneDeleted: "Scene deleted.",
    stageMovedBack: (stage: string) => `The project moved back to the ${stage} stage.`,
  },
  rewrite: {
    open: "Rewrite with AI",
    title: "Rewrite this scene",
    instructionLabel: "How should it change?",
    placeholder: "e.g. shorter, funnier, simpler words for children",
    presets: {
      shorter: "Shorter",
      dramatic: "More dramatic",
      simpler: "Simpler words",
      funnier: "Funnier",
    },
    submit: "Rewrite",
    working: "Rewriting…",
    current: "Current",
    suggested: "Suggested",
    apply: "Use this text",
    applyLines: "Use these lines",
    applyHint: "The text goes into the editor; save or approve it as usual.",
    discard: "Discard",
    imagePromptChanged: "The image prompt changes too.",
    narrator: "Narrator",
  },
  recurringSubjects: {
    title: "Recurring subjects",
    intro:
      "People, animals, places, or objects that appear in several scenes. Each one is drawn from the same description in every scene that shows it. Changing one sends the images of those scenes back to draft.",
    empty: "Nothing recurs yet. Add a subject to keep it looking the same across scenes.",
    name: (number: number) => `Subject ${number}`,
    description: "Description (English)",
    descriptionHint: "How it looks: kind, size, colours, clothes or markings. No action, no place.",
    shownIn: "Shown in scenes",
    sceneToggle: (number: number) => `Scene ${number}`,
    add: "Add subject",
    remove: "Remove",
    removeLabel: (name: string) => `Remove “${name}”`,
    save: "Save subjects",
    saving: "Saving…",
    saveHint: "Unsaved changes",
    duplicateName: "Give every subject its own name.",
  },
  storyOutline: {
    title: "Story outline",
    intro:
      "The plan the script was written from: the hook, the turns, the landing, and one line per scene. Read-only; edit the scenes themselves.",
    hook: "Hook",
    beats: "Beats",
    landing: "Landing",
    scenes: "Scenes",
    show: "Show the outline",
    hide: "Hide the outline",
  },
  scriptAssistant: {
    title: "Script assistant",
    intro: "A quick pass over the scenes before you approve the script.",
    checklistTitle: "Checklist",
    ready: "Ready",
    needsAttention: "Review",
    contentReady: "Every scene has spoken text",
    contentMissing: (count: number) =>
      count === 1 ? "1 scene still needs spoken text" : `${count} scenes still need spoken text`,
    visualReady: "Every scene has visual direction",
    visualMissing: (count: number) =>
      count === 1
        ? "1 scene still needs an image prompt"
        : `${count} scenes still need image prompts`,
    approvalReady: "Every scene is approved",
    approvalPending: (count: number) =>
      count === 1 ? "1 scene is waiting for approval" : `${count} scenes are waiting for approval`,
    focusTitle: "Review these scenes",
    reviewScene: (number: number) => `Review scene ${number}`,
    tip: "Keep each scene focused so the voiceover has room to breathe.",
    lengthTitle: "Estimated length",
    lengthHint: "From the words, at about 2.5 per second.",
    target: (duration: string) => `Target ${duration}`,
    sceneLength: (scene: number, duration: string) => `Scene ${scene}: ${duration}`,
    longScene: (scene: number, duration: string) =>
      `Scene ${scene} runs about ${duration}: longer than one short shot of 6 s, so its clip costs and takes more. Consider splitting it.`,
  },
  scene: {
    heading: (number: number) => `Scene ${number}`,
    shots: {
      close_up: "Close-up",
      medium_two_shot: "Medium shot",
      wide: "Wide shot",
    } satisfies Record<SceneShot, string>,
    dialogueOnScreen: "lip-sync",
    shotHint:
      "The script's plan for this scene. Speakers seen on screen suit lip-sync; a wide shot suits a camera move.",
    narration: "Narration",
    imagePrompt: "Image prompt",
    unsaved: "Unsaved changes",
    approve: "Approve",
    approving: "Approving…",
    savingBeforeApprove: "Saving…",
    moveUp: (number: number) => `Move scene ${number} up`,
    moveDown: (number: number) => `Move scene ${number} down`,
    delete: (number: number) => `Delete scene ${number}`,
    deleteTitle: "Delete this scene?",
    deleteBody: "Its image and audio versions are deleted too. This can't be undone.",
    emptyField: (field: string) => `${field} can't be empty.`,
    split: (number: number) => `Split scene ${number} at the cursor`,
    splitHint: "Place the cursor where the new scene should begin (save your edits first).",
    splitDone: "The scene was split in two.",
    mergeNext: (number: number) => `Merge scene ${number} with the next one`,
    mergeTitle: "Merge with the next scene?",
    mergeBody:
      "The next scene's text is added to the end of this one. Its image, audio, and clip are deleted, and this scene goes back to review.",
    mergeConfirm: "Merge",
    mergeDone: "The scenes were merged.",
    add: "Add scene",
    addTitle: "New scene",
    adding: "Adding…",
  },
  storyboard: {
    heading: "Storyboard",
    intro: "One image per scene. Review each one: approve it, regenerate it, or edit its prompt.",
    notReached: "Approve every scene script and continue from the Script stage to generate images.",
    noScenesTitle: "No scenes yet",
    noScenesBody: "Write and approve the script first. Each scene gets one image.",
    movedBackToScript:
      "A scene's narration changed, so the project is back at the Script stage. Approve it on the Script page and continue to work on images again.",
    pastStage: (stage: string) =>
      `This project is at the ${stage} stage. Changing an image moves it back to review.`,
    generate: {
      needsReferenceTitle: "Step 1: generate scene 1",
      needsReferenceBody:
        "Scene 1's image becomes the character reference for every other scene, so people and places look the same throughout the video.",
      needsReferenceButton: "Generate scene 1",
      referenceGeneratingTitle: "Generating scene 1…",
      referenceGeneratingBody:
        "When it is ready, review and approve it. The other scenes are generated after that.",
      referencePendingTitle: "Step 2: approve scene 1",
      referencePendingBody:
        "Approve scene 1's image to use it as the reference, or regenerate it until it looks right.",
      readyTitle: "Step 3: generate the remaining scenes",
      readyBody: "Scene 1 is approved and will be the character reference for these images.",
      readyButton: (count: number) =>
        count === 1 ? "Generate the remaining scene" : `Generate the remaining ${count} scenes`,
      skipButton: "Generate all without a reference",
      skipHint:
        "Faster, but characters may look different from scene to scene. Use it when scenes share no recurring people or places.",
      skipTitle: "Generate every image without a reference?",
      skipBody:
        "All scenes lacking an image are generated at once, without scene 1 as a character reference. Characters and places may not match between scenes.",
      skipConfirm: "Generate without reference",
      autoContinue: "Start the remaining scenes as soon as I approve scene 1",
    },
    twoCandidates: (label: string) => `${label} · two candidates`,
    continue: "Continue to voiceover",
    continuing: "Continuing…",
    continueNeedsReview: "Some images changed and need review before continuing.",
  },
  image: {
    reference: "Reference",
    referenceHint: "The character reference for the other scenes",
    narrationPreview: "Narration",
    empty: "No image yet",
    generating: "Generating image…",
    failedTitle: "Image generation failed",
    blocked:
      "Blocked by Gemini. Real names, club crests or brand names in the prompt often cause this.",
    failedReason: (reason: string | null) => reason ?? "No details were given.",
    regenerate: "Regenerate",
    approve: "Approve",
    approving: "Approving…",
    enlarge: (number: number) => `Enlarge scene ${number} image`,
    alt: (number: number, version: number) => `Scene ${number} image, version ${version}`,
    staleHint:
      "This image no longer matches its prompt. Regenerate it, or restore another version.",
    reviewTitle: "Check before approving",
    reviewHint: "An automatic check noticed this. Look at the picture; approving is up to you.",
    issueCodes: {
      character_count: "Characters",
      faces_hidden: "Faces",
      text_in_image: "Text in the picture",
      style_mismatch: "Style",
      anatomy: "Hands and body",
      physics: "Physics",
      identity: "Looks",
      composition: "Framing",
      missing_prop: "Missing detail",
      open_edge: "Open edge",
      other: "Other",
    } satisfies Record<ImageIssueCode, string>,
    severity: { major: "Major", minor: "Minor" } satisfies Record<IssueSeverity, string>,
    autoFixed: "Fixed automatically",
    autoFixedHint:
      "Quality mode edited this image once because the check found a major issue. The first version is in the history.",
    chosenCandidate: "Better of two candidates",
    chosenCandidateHint:
      "Quality mode drew two images and kept the one with fewer problems. The other is in the history.",
    autoFixSkipped: {
      budget: "Not fixed automatically: it would pass the series spending limit.",
      blocked: "Not fixed automatically: the scenes could not change at that moment.",
    },
    editPrompt: "Edit prompt",
    imagePrompt: "Image prompt",
    editWithWords: "Change with words",
    backgroundCrowd: "Crowd in background",
    backgroundCrowdHint:
      "For a stadium or a busy street: people far behind the main subjects, out of focus. Changing it sends the image back to draft.",
    backgroundCrowdConfirmTitle: (scene: number) => `Change the crowd in scene ${scene}?`,
    editLabel: "What should change?",
    editPlaceholder: "e.g. make the sky stormy, add a lighthouse on the hill",
    editHint: "A new version is made from this image; everything you don't mention stays the same.",
    editSubmit: "Apply the change",
    editing: "Starting…",
  },
  imageVersions: {
    toggle: (count: number | null) => (count === null ? "Versions" : `Versions (${count})`),
    loading: "Loading versions…",
    loadError: "Couldn't load versions.",
    empty: "No versions yet.",
    version: (version: number) => `Version ${version}`,
    current: "Current",
    restore: "Use this version",
    restoring: "Restoring…",
    restoreLabel: (version: number) => `Use version ${version}`,
    restoredHint: "The restored version goes back to review.",
    otherPrompt: "Made from a different prompt",
    noFile: "No image",
    compare: "Compare",
    compareLabel: (version: number) => `Compare image version ${version}`,
    comparisonTitle: "Compare versions",
    currentImage: "Current image",
    selectedImage: (version: number) => `Version ${version}`,
  },
  mediaVersions: {
    notFinished: "Not finished",
    lines: "Lines",
  },
  prices: {
    toFinish: (usd: string) => `To finish: ${usd}`,
  },
  cancelJob: {
    cancel: "Cancel",
    cancelling: "Cancelling…",
    label: (job: string) => `Cancel: ${job}`,
    clipTitle: "Cancel this clip?",
    clipBody:
      "A clip waiting on RunPod is stopped there; the time it already used is still charged.",
    confirm: "Cancel the clip",
  },
  lightbox: {
    close: "Close",
    title: (number: number) => `Scene ${number}`,
  },
  voiceover: {
    narratorGender: (name: string) =>
      `The narrator's voice and ${name}'s voice are of different genders. Check that this is what you want.`,
    heading: "Voiceover",
    intro:
      "One narration track per scene. Listen to each one, approve it or regenerate it, and fix the narration text if needed.",
    notReached:
      "Approve every scene script and continue from the Script stage to make the voiceover.",
    parallel:
      "The voiceover can be made while the storyboard is reviewed. Continue from the Storyboard page once every image is approved.",
    noScenesTitle: "No scenes yet",
    noScenesBody: "Write and approve the script first. Each scene gets one narration track.",
    movedBackToScript:
      "A narration changed, so the project is back at the Script stage. Confirm the new text on its scene below to continue here.",
    pastStage: (stage: string) =>
      `This project is at the ${stage} stage. Changing audio moves it back to review.`,
    generateTitle: "Generate narration audio",
    generateBody: (count: number) =>
      count === 1
        ? "1 scene has no audio yet."
        : `${count} scenes have no audio yet. They are generated in parallel.`,
    generateButton: (count: number) =>
      count === 1 ? "Generate audio for 1 scene" : `Generate audio for ${count} scenes`,
    queued: (count: number) =>
      count === 1
        ? "1 audio track is being generated."
        : `${count} audio tracks are being generated.`,
    textConfirmed:
      "Text confirmed. Regenerate this scene's audio so the narration matches the new text.",
    stillAtStage: (stage: string) =>
      `Text confirmed. The project is at the ${stage} stage until every scene script and image is approved.`,
    continue: "Continue to animation",
    continuing: "Continuing…",
    continueNeedsReview: "Some audio changed and needs review before continuing.",
  },
  stylePresets: {
    label: "Quick styles",
    presets: {
      illustration: "Illustration",
      render3d: "3D",
      photo: "Photo",
      product: "Product shot",
      anime: "Anime",
      watercolor: "Watercolour",
      documentary: "Documentary",
    },
  },
  dub: {
    title: "Another language",
    intro:
      "Make a copy of this video in another language: the narration is translated, the images and clips are kept, and the voiceover is made again. Review the translation on the copy's Script page.",
    language: "Language",
    make: "Make the copy",
  },
  publish: {
    title: "Publish kit",
    intro:
      "A title, description, tags, and chapters for YouTube and other platforms, written from what the video says, and a thumbnail. Small paid AI calls.",
    write: "Write the kit",
    rewrite: "Write again",
    writing: "Writing…",
    videoTitle: "Title",
    description: "Description",
    tags: "Tags",
    tagsHint: "Separate tags with commas.",
    chapters: "Chapters",
    noChapters:
      "No chapters: they need a video rendered with this version of the studio, at least 3 chapters, and 10 seconds or more each.",
    saved: "Publish kit saved.",
    copyTitle: "Copy title",
    copyDescription: "Copy description with chapters",
    copyTags: "Copy tags",
    copied: "Copied.",
    copyFailed: "Couldn't copy; select the text and copy it yourself.",
    thumbnail: "Thumbnail",
    thumbnailHint:
      "Drawn from the first scene's image with the title in large letters. Check the spelling before you post it.",
    thumbnailAlt: "Thumbnail of the video",
    draw: "Draw thumbnail",
    drawAgain: "Draw again",
    drawing: "Drawing…",
    download: "Download",
    deleteThumbnails: "Delete thumbnails",
    deleteThumbnailsTitle: "Delete the thumbnails?",
    deleteThumbnailsBody:
      "Every thumbnail drawn for this video is deleted. You can draw one again later (a paid image).",
    deleteKit: "Delete publish kit",
    deleteKitTitle: "Delete the publish kit?",
    deleteKitBody:
      "The title, description, tags, chapters, and thumbnails are deleted. You can write the kit again later (a small paid call).",
    deleted: "Deleted.",
  },
  shorts: {
    title: "Shorts",
    scene: (number: number) => `Scene ${number}`,
    intro:
      "Cut chosen scenes of the finished video into a vertical 9:16 short for Shorts, Reels, and TikTok, with word-by-word captions. Free.",
    scenes: "Scenes",
    framing: "Framing",
    framings: {
      blur: "Whole frame over a blurred copy",
      crop: "Crop to the centre",
    },
    captions: "Word-by-word captions",
    make: (count: number) =>
      count === 0
        ? "Make short (free)"
        : count === 1
          ? "Make short of 1 scene (free)"
          : `Make short of ${count} scenes (free)`,
    making: "Making the short…",
    playerLabel: "Short",
    download: "Download",
    delete: "Delete",
    deleteTitle: "Delete this short?",
    deleteBody: "The short's video is deleted. You can make it again from the render for free.",
  },
  captionStyle: {
    label: "Caption style",
    plain: "Sentences",
    highlight: "Word by word",
  },
  reuse: {
    button: "Use this version again",
    using: "Restoring…",
    hint: "Back to review without a new generation, when nothing it was made from has changed.",
    changedTitle: "This version can't be used again",
    changed: (inputs: string) =>
      `Changed since it was made: ${inputs}. Make a new version instead.`,
    changedUnknown: "Something it was made from has changed. Make a new version instead.",
    inputs: {
      image_prompt: "the image prompt",
      characters: "the characters shown",
      reference_image: "a reference image",
      scene_image: "the scene image",
      motion_prompt: "the motion prompt",
      speech: "the speech",
      regions: "the characters' boxes",
      end_frame: "the end frame",
      end_state: "the end state",
      duration: "the scene length",
      text: "the text",
      voice: "the voice",
      style: "the delivery style",
      pronunciation: "the pronunciation list",
      background_crowd: "the crowd in the background",
    } satisfies Record<ReuseInput, string>,
  },
  sceneImageInputs: {
    confirmTitle: (scene: number) => `Change what scene ${scene} shows?`,
    confirmBody: (scene: number) =>
      `This sends scene ${scene}'s image, its end frame, and its clip back to draft.`,
    confirm: "Change it",
  },
  restyle: {
    button: (names: string) => `Draw ${names} in this video's style`,
    hint: "An edit of this image that redraws only them in the project's style.",
  },
  startFrom: {
    open: "Start from another scene's image",
    sceneLabel: "Start from",
    sceneOption: (scene: number) => `Scene ${scene}`,
    instructionLabel: "What should change?",
    instructionPlaceholder: "e.g. the same room at night, the girl now sits at the table",
    hint: "A new version of this scene is made by editing that scene's approved image.",
    submit: "Make it",
    starting: "Starting…",
  },
  ownMedia: {
    uploadImage: "Upload my image",
    chooseImage: "Choose image",
    uploadVideo: "Upload my video",
    uploading: "Uploading…",
  },
  scriptSource: {
    label: "Start from",
    modes: {
      topic: "The topic",
      own: "My own script",
      material: "A text or web page",
    },
    ownLabel: "Your script",
    ownHint:
      "Your words stay as they are. Each paragraph becomes a scene (separate them with an empty line); a script without paragraphs is split into scenes of about 6 seconds.",
    materialLabel: "Text to base it on",
    materialHint: "An article, notes, or a product description. The script uses its facts.",
    urlLabel: "Or a web page",
    urlHint: "A public page; its text is read when the script is written.",
    urlInvalid: "Enter an address that starts with http:// or https://.",
    submit: {
      topic: "Generate script",
      own: "Split into scenes",
      material: "Write the script",
    },
  },
  clipSource: {
    label: "Clip",
    ai: "AI video",
    lip_sync: "Lip-sync",
    camera: "Camera move",
    free: "free",
    providers: {
      gemini: "Veo",
      placeholder: "test clip",
      camera: "server",
      upload: "your video",
      runpod_wan: "Wan",
      runpod_talking_head: "InfiniteTalk",
    },
    problems: {
      engine_not_allowed: "Not available for your account",
      engine_not_configured: "Not set up on this server",
      no_character_shown: "No character is shown in the image",
      no_speaker_shown: "No character in the image speaks",
      too_many_characters: "Lip-sync works with up to 4 characters in the image",
      regions_missing: "Each speaking character needs a box first",
      audio_not_approved: "Approve the scene's audio first",
      end_frame_missing: "Approve the end frame first",
      feature_disabled: "Switched off for your account right now",
    },
    lipSyncHintNarration:
      "The lips of the face in the image follow the voiceover. Use it only when the image shows one speaking face. The clip lasts exactly as long as the speech and plays at normal speed.",
    lipSyncHintEpisode:
      "Each character in the image moves its lips only while its own lines play (up to 4 characters). The clip lasts exactly as long as the scene and plays at normal speed.",
    cameraHint:
      "A slow zoom or pan over the approved image, drawn on the server. It costs nothing and needs no motion prompt.",
    make: "Make camera clip (free)",
    remake: "Make it again (free)",
  },
  characterRegions: {
    heading: "Characters in the picture",
    imageAlt: (scene: number) => `Scene ${scene} image with the characters marked`,
    detect: "Find characters",
    detectAgain: "Detect again",
    detectHint:
      "The text model finds the characters on the image: a small paid call. Boxes you drew are replaced.",
    detecting: "Finding the characters in the picture…",
    notDetected: "Where the characters are is not known yet. Find them, or draw their boxes.",
    edit: "Edit boxes",
    save: "Save boxes",
    addBox: "Add box",
    removeBox: "Remove box",
    addBoxLabel: (name: string) => `Add a box for ${name}`,
    removeBoxLabel: (name: string) => `Remove the box of ${name} (not in the picture)`,
    boxLabel: (name: string) =>
      `Box of ${name}. Drag it to move it, or its corner to resize it. Arrow keys move it; Shift with an arrow key resizes it.`,
    speaks: "speaks",
    silent: "does not speak",
    notVisible: "not in the picture",
    missingSpeakers: (names: string) => `A speaking character needs a box: ${names}.`,
    hint: "Each character's voice moves only the lips inside its box; a character who does not speak keeps its mouth closed.",
    hintOtherSource:
      "Only a lip-sync clip uses these boxes: each character's voice then moves only the lips inside its box.",
    editHint:
      "Drag a box to move it and its corner to resize it. Cover the whole head with a little room around it.",
    clipGoesBack:
      "Saving other boxes sends this lip-sync clip back to draft; a new clip is paid again.",
  },
  voiceGallery: {
    listen: (name: string) => `Listen to ${name}`,
    stop: (name: string) => `Stop ${name}`,
    making: (name: string) => `Making a sample of ${name}…`,
    hint: "▶ plays a short sample in this language. The first listen of a voice makes it (about one credit) and keeps it for next time.",
    previewHint: "▶ plays the voice's own preview from ElevenLabs (free).",
    customVoice: "Designed or custom voice",
    search: "Search voices",
    searchPlaceholder: "Name or tag",
    noMatch: "No voice matches this search.",
    tags: {
      young: "Young",
      middle_aged: "Middle aged",
      old: "Old",
      american: "American",
      british: "British",
      australian: "Australian",
      calm: "Calm",
      casual: "Casual",
      confident: "Confident",
      warm: "Warm",
      deep: "Deep",
      professional: "Professional",
      narrative_story: "Narration",
      narration: "Narration",
      conversational: "Conversational",
      social_media: "Social media",
      characters_animation: "Characters",
      informative_educational: "Educational",
      entertainment_tv: "Entertainment",
      advertisement: "Advertising",
      news: "News",
    },
  },
  voice: {
    label: "Voice",
    loading: "Loading voices…",
    loadError: "Couldn't load voices.",
    empty: "This provider has no voices for the narration language.",
    save: "Change voice",
    saving: "Saving…",
    hint: "Changing it sends the existing audio back to draft.",
    changedTitle: (voice: string) => `Voice changed to ${voice}`,
    changedBody: "The existing audio used the previous voice, so it went back to draft.",
    regenerateAll: "Regenerate all audio with the new voice",
    regenerateAllTitle: "Regenerate all audio?",
    regenerateAllBody: (count: number) =>
      `A new version is generated for all ${count} scenes with the current voice and narration style. Approved audio goes back to review; old versions are kept.`,
    regenerateAllConfirm: "Regenerate all",
  },
  ttsProvider: {
    names: {
      gemini: "Gemini TTS",
      elevenlabs: "ElevenLabs",
    } satisfies Record<TtsProviderName, string>,
    unavailableReason: (name: string, reason: string) => `${name} is unavailable: ${reason}`,
    loadError: "Couldn't check whether Gemini TTS is available.",
    label: "Voice provider",
    hints: {
      gemini: "Voices speak every language the model knows.",
      elevenlabs:
        "Paid by the platform, by the character. Expressive voices; delivery tags like [whispers] on each line.",
    } satisfies Record<TtsProviderName, string>,
    switchTitle: (name: string) => `Switch the voices to ${name}?`,
    switchBody:
      "Every character and the narrator get a voice of the new provider (shown as voice replacement notices). Audio of unfinished episodes made with the old voices goes back to draft; open voice suggestions and designed voices are discarded. Completed episodes are not touched.",
    switchProjectBody:
      "The narrator gets a voice of the new provider, and the existing audio goes back to draft.",
    switchConfirm: "Switch provider",
    pickVoice: "Pick a voice of the new provider, or save to get a default one.",
    noSample: "No preview for this voice",
    projectUnavailableTitle: (name: string) => `${name} is not available`,
    projectUnavailableBody: (reason: string) =>
      `${reason} Audio can't be generated until it is configured on the server; existing audio is kept.`,
  },
  speechPace: {
    label: "Pace",
    hint: "How fast the voice speaks. Changing it sends the existing audio back to draft.",
    newHint: "How fast the narrator speaks.",
    characterHint: "How fast this character speaks in every line.",
    options: { slow: "Slower", normal: "Normal", fast: "Faster" },
  },
  narrationStyle: {
    label: "Narration style",
    hint: "Optional. How the voice speaks, e.g. “calm documentary narrator, medium pace”.",
    usedHint: "Changing it sends the existing audio back to draft.",
    save: "Save style",
    saving: "Saving…",
    tooLong: (max: number) => `Keep the narration style under ${max} characters.`,
    changedTitle: "Narration style changed",
    changedBody: "The existing audio used the previous style, so it went back to draft.",
    regenerateAll: "Regenerate all audio with the new style",
  },

  audio: {
    empty: "No audio yet",
    generate: "Generate audio",
    generating: "Generating audio…",
    failedTitle: "Audio generation failed",
    failedReason: (reason: string | null) => reason ?? "No details were given.",
    regenerate: "Regenerate",
    approve: "Approve",
    approving: "Approving…",
    player: (number: number) => `Scene ${number} narration`,
    duration: (duration: string) => `Duration ${duration}`,
    thumbnail: (number: number) => `Scene ${number} image`,
    noImage: "No image",
    staleHint: "This audio no longer matches its narration. Regenerate it.",
    subtitles: "Subtitles",
    subtitlesError: "Couldn't load subtitles.",
    editNarration: "Edit narration",
    narration: "Narration",
    scriptNeedsConfirm: "The narration changed. Confirm the text to continue with its audio.",
    confirmText: "Confirm text",
    confirmingText: "Confirming…",
    nowPlaying: "Now playing",
    needsApprovedScript: "Confirm the narration before generating audio.",
  },
  playAll: {
    title: "Listen to the whole narration",
    body: "Plays every scene's audio in order, so you can review it before approving.",
    total: (duration: string) => `Total ${duration}`,
    trackCount: (playable: number, total: number) =>
      playable === total ? `${total} scenes` : `${playable} of ${total} scenes have audio`,
    play: "Play all",
    pause: "Pause",
    resume: "Resume",
    next: "Next scene",
    stop: "Stop",
    nowPlaying: (number: number, position: number, count: number) =>
      `Scene ${number} · ${position} of ${count}`,
    finished: "Finished playing all scenes.",
    empty: "No audio to play yet.",
  },
  /** M45: the Zoetale end card on videos of plans that have it. */
  endCard: {
    label: (plan: string) => `Zoetale end card (${plan} plan)`,
    upgrade: "Upgrade to remove",
    freePlan: "Free",
  },
  render: {
    heading: "Render",
    intro:
      "Turn the approved clips and narration into the final video. Watch it, then approve it or render again.",
    notReached:
      "Approve every scene's clip and continue from the Animation stage to render the video.",
    summaryTitle: "Video summary",
    sceneCount: (count: number) => (count === 1 ? "1 scene" : `${count} scenes`),
    summaryLabels: {
      scenes: "Scenes",
      duration: "Length",
      aspectRatio: "Aspect ratio",
      voice: "Voice",
    },
    aspectRatio: (ratio: string, resolution: string) => {
      const [long, short] = resolution === "1080p" ? [1920, 1080] : [1280, 720];
      return ratio === "9:16"
        ? `9:16 · vertical (${short}×${long})`
        : `16:9 · landscape (${long}×${short})`;
    },
    subtitles: "Burn in subtitles",
    subtitlesHint: "The narration text is drawn onto the video. Rendering takes a bit longer.",
    subtitlesUnavailable:
      "Not available: the server's ffmpeg was built without the subtitles filter. The video is rendered without subtitles.",
    subtitlesChecking: "Checking whether the server can burn in subtitles…",
    start: "Render video",
    renderingTitle: "Rendering the video…",
    renderingBody: "This can take a few minutes. You can leave this page; rendering continues.",
    queued: "Waiting to start…",
    progressLabel: "Render progress",
    progressPercent: (percent: number) => `${percent}%`,
    playerLabel: (title: string) => `Final video: ${title}`,
    readyTitle: "Your video is ready",
    readyBody: "Watch it from start to end. Approve it to finish the project, or render it again.",
    version: (version: number) => `Version ${version}`,
    download: "Download",
    downloadLabel: (title: string) => `Download the video “${title}”`,
    approve: "Approve video",
    approving: "Approving…",
    rerender: "Re-render",
    rerenderTitle: "Render the video again?",
    rerenderBody:
      "A new version replaces the approved video, so the project goes back to the Render stage until you approve it. The current file is kept.",
    rerenderConfirm: "Render again",
    completedTitle: "Project completed",
    completedBody: "The video is approved. Download it or go back to your projects.",
    backToProjects: "Back to projects",
    failedTitle: "Rendering failed",
    failedReason: (reason: string | null) => reason ?? "No details were given.",
    invalidatedTitle: "The video is out of date",
    invalidatedScenesChanged:
      "Scenes were added, removed, or reordered after this video was rendered.",
    invalidatedBlockers: "These changed after the video was rendered and need approval again:",
    blocker: {
      script: (scene: number) => `Scene ${scene}: narration`,
      image: (scene: number) => `Scene ${scene}: image`,
      audio: (scene: number) => `Scene ${scene}: audio`,
      clip: (scene: number) => `Scene ${scene}: video clip`,
    },
    invalidatedRerender: "Render the video again to include the changes.",
  },
  animation: {
    heading: "Animation",
    intro:
      "Every scene becomes a short video clip made from its approved image. Write or edit each scene's motion prompt, check the cost, then generate and approve the clips.",
    notReached:
      "Approve every scene's image and audio and continue from the Voiceover stage to animate the scenes.",
    pastStage: (stage: string) =>
      `The project is at the ${stage} stage. Changing a clip here sends it back to Animation.`,
    settings: (engine: string, resolution: string, price: string) =>
      `${engine} · ${resolution} · ${price}`,
    settingsLabel: "AI video",
    settingsHint: "Set on the series (episodes) or when the project was created.",
    mouthMotion: (label: string) => `Mouths: ${label}`,
    writePrompts: "Write motion prompts",
    rewritePrompts: "Rewrite every motion prompt",
    writingPrompts: "Writing motion prompts…",
    writingPromptsHint:
      "Motion prompts are being written from the images. It takes a few seconds; the clips can be made after that.",
    rewriteAllClipsWarning:
      "Scenes that already have a clip get a new prompt too, and their clip goes back to draft: a new clip is paid again. To rewrite one scene only, use Rewrite on its card.",
    testMode:
      "Test mode: the server makes clips with the free placeholder, a slow zoom over each image, not with Wan. To animate with Wan 2.2, set VIDEO_PROVIDER=runpod_wan and the RunPod settings in the backend's .env and restart it; clips are paid then.",
    promptsHint:
      "Motion prompts are written from each approved image, the scene's speech, and the mouth setting.",
    generateAll: (cost: string) => `Generate all clips (≈ ${cost})`,
    generatingAll: "Starting…",
    regenerateAll: (cost: string) => `Regenerate every clip (≈ ${cost})`,
    generateMissingTitle: "Generate the missing clips?",
    generateMissingBody: (count: number, cost: string) =>
      count === 1
        ? `One clip is generated for about ${cost} (GPU time; the recorded cost can differ).`
        : `${count} clips are generated for about ${cost} (GPU time; the recorded cost can differ).`,
    regenerateAllTitle: "Regenerate every clip?",
    regenerateAllBody: (cost: string) =>
      `Every scene gets a new clip at the full price again: about ${cost}. The current clips are kept as older versions.`,
    regenerateAllConfirm: "Regenerate all",
    estimateLoading: "Estimating the cost…",
    estimateError: "Couldn't estimate the cost.",
    nothingMissing: "Every scene has a clip.",
    blockedHint: "Some scenes can't be animated yet; see the notes on their cards.",
    totalLabel: "Estimated cost",
    costNoteCompute:
      "Estimated from the GPU time a clip takes, and paid also for clips you later reject. Each clip's real GPU time is recorded when it finishes, so the final amount can differ.",
    free: "Free (placeholder video)",
    soundAfterClips: (cost: string) =>
      `Then a sound is generated for each AI clip whose scene keeps its sound: ≈ ${cost} in all, queued after each clip and skipped past the budget.`,
    continue: "Continue to render",
    continuing: "Continuing…",
    continueNeedsReview: "Some clips changed and need review before continuing.",
    noScenesTitle: "No scenes yet",
    noScenesBody: "Write and approve the script first.",
    costChanged:
      "The price changed since the estimate was shown. Check the new estimate and try again.",
  },
  clip: {
    heading: (scene: number) => `Scene ${scene}`,
    narrator: "Narrator",
    empty: "No clip yet",
    generating: "Generating clip…",
    rewritePrompt: "Rewrite",
    rewritingPrompt: "Writing…",
    rewritePromptTitle: "Rewrite this scene's motion prompt?",
    rewritePromptClipWarning:
      "This scene's clip goes back to draft with a new prompt, and a new clip is paid again. Other scenes are not touched.",
    testClip: "Test clip: a slow zoom made without Wan. Make it again once Wan is on.",
    generatingHint: "A video model is working on it; this can take a few minutes.",
    failedTitle: "Clip generation failed",
    continueSummary: (done: number, total: number, cost: string) =>
      `Parts finished and kept: ${done} of ${total}. Continue makes only the rest, for ${cost}.`,
    continue: (cost: string) => `Continue (${cost})`,
    continuing: "Starting…",
    failedReason: (reason: string | null) => reason ?? "No details were given.",
    playerLabel: (scene: number, version: number) => `Scene ${scene} clip, version ${version}`,
    imageAlt: (scene: number) => `Scene ${scene} image (the clip's first frame)`,
    staleHint: "This clip no longer matches its scene. Regenerate it, or restore another version.",
    split: {
      hint: (duration: string) =>
        `This shot runs ${duration}. Two short shots cost less and animate better.`,
      button: "Split into two shots",
      title: "Split into two shots?",
      body: "The scene becomes two scenes. Its clip goes back to draft, and the shorter part's image and audio go back for review before new clips are made.",
      confirm: "Split",
      done: "The scene was split in two.",
    },
    motionPrompt: "Motion prompt",
    motionPromptHint: "English. What moves in the shot, starting from the image.",
    speechInPrompt: (words: string) =>
      `This prompt describes speech (${words}). An AI clip is not lip-synced: moving lips will not match the voices. Use lip-sync for dialogue, or replace these words with visible motion such as "she nods and smiles".`,
    motionPromptEmpty: "No motion prompt yet. Write one, or let the app write them all.",
    plan: "Plan",
    cost: "Cost",
    generate: (cost: string) => `Generate clip (${cost})`,
    regenerate: (cost: string) => `Regenerate (${cost})`,
    regenerateHint: "A new clip costs the full price again.",
    approve: "Approve",
    approving: "Approving…",
    blocker: {
      image: "Approve the scene's image on the Storyboard page first.",
      audio:
        "Approve the scene's audio on the Voiceover page first: the clip length comes from it.",
      motion_prompt: "Write a motion prompt first.",
      too_long: "The scene is too long for one clip. Split it on the Script page.",
      generating: "The clip is being generated.",
      source:
        "The chosen clip source can't be used for this scene (see why above). Choose another.",
      regions:
        "The clip waits for a box around each speaking character: find or draw them in “Characters in the picture” above.",
      end_frame: "The clip waits for its end frame: make and approve it above, or switch it off.",
    },
  },
  stageBar: {
    playEpisode: "Episode",
    playVideo: "Video",
    playEpisodeLabel: "Watch the whole episode",
    playVideoLabel: "Watch the whole video",
    nothingToPlay: "No scene has a finished clip with approved voiceover yet.",
    toFinish: (cost: string) => `To finish ≈ ${cost}`,
    toFinishHint:
      "The estimated cost of the missing clips and the sounds that follow them (GPU time; the recorded cost can differ).",
  },
  fullPreview: {
    title: "Watch the cut",
    intro:
      "Every finished scene in order, with its voiceover and ambience, cut as the render will cut it. Nothing is rendered or paid for.",
    sceneOf: (scene: number, total: number) => `Scene ${scene} of ${total}`,
    timelineLabel: "Scenes of the cut",
    jumpTo: (scene: number) => `Go to scene ${scene}`,
    previous: "Previous scene",
    next: "Next scene",
    skipped: (count: number) =>
      count === 1
        ? "1 scene has no finished clip with approved voiceover yet and is skipped."
        : `${count} scenes have no finished clip with approved voiceover yet and are skipped.`,
  },
  clipPreview: {
    modeLabel: "Clip preview",
    modes: { voiceover: "With voiceover", clip: "Clip only" },
    play: "Play",
    pause: "Pause",
    position: "Position in the scene",
    playerLabel: (scene: number, version: number) =>
      `Scene ${scene} clip, version ${version}, with voiceover`,
    matchesRender:
      "Played with the scene's approved voiceover, slowed down or cut as in the final video.",
    silentClip: "The clip alone plays silent.",
    ambienceHeard: "The clip's own sound plays quietly under the voices, as in the final video.",
    ambienceNotHeard: "The clip's own sound is not used in this scene.",
  },
  ambience: {
    label: "Clip sound",
    defaultOption: (mode: "keep" | "drop") =>
      mode === "keep" ? "Default (keep)" : "Default (drop)",
    options: { keep: "Keep under the voices", drop: "Drop" },
    hint: "The clip's own sound (generated, an uploaded clip's, or an older Veo clip's) plays quietly under the voices and is lowered while anyone speaks. Changing it makes the final video draft.",
    saving: "Saving…",
    none: "This clip has no sound of its own.",
    restore: "Restore ambience (free)",
    restoring: "Restoring…",
    restoreHint:
      "Made before the clip's sound was kept: it may still be in the downloaded segments. Nothing is paid.",
    settingLabel: "Clip sound (default for every scene)",
    noEngineLine: "This server makes no clip sound. Uploaded clips keep their own sound.",
    settingOptions: {
      keep: "Keep the clips' own sound under the voices",
      drop: "Drop it (voices only)",
    },
    settingHint:
      "Each scene can override it on the Animation page. Applies to videos rendered afterwards. AI clips have no sound of their own unless this server generates one; uploaded clips do.",
    talkingVoices:
      "With talking mouths Veo made voices of its own for the moving lips (often in English), and they are part of this older clip's sound. If you hear them under the voiceover, choose Drop.",
  },
  clipSound: {
    generate: (cost: string) => `Generate sound · ≈ ${cost}`,
    generateAgain: (cost: string) => `Generate sound again · ≈ ${cost}`,
    generating: "Starting…",
    making: "Making the sound…",
    failed: (reason: string) => `The sound could not be made: ${reason}`,
    hint: "Made from the finished clip by AI; the clip itself does not change.",
    hintFromDescription:
      "Made by AI from the scene's sound description; the clip itself does not change.",
    nonCommercial:
      "Non-commercial: this sound model (MMAudio) is licensed for non-commercial use only.",
    problems: {
      engine_not_allowed: "Generated sound is not available for your account.",
      engine_not_configured: "Generated sound is not set up on this server.",
      too_long: "This clip is too long for a generated sound.",
      no_prompt:
        "This scene has no sound description yet. Rewrite its motion prompt: that writes one too.",
    },
  },
  versionCompare: {
    title: "Compare versions",
    openLarge: "Open large",
    restoreThis: "Restore this one",
    restoreThisLabel: (version: number) => `Restore version ${version}`,
    playBoth: "Play both",
    pauseBoth: "Pause both",
    position: "Position in both clips",
    pickOneMore: "Pick one more version to compare.",
    current: (version: number) => `Current · v${version}`,
    version: (version: number) => `Version ${version}`,
    clipLabel: (version: number) => `Clip version ${version}`,
  },
  clipVersions: {
    toggle: (count: number | null) => (count === null ? "Versions" : `Versions (${count})`),
    loading: "Loading versions…",
    loadError: "Couldn't load versions.",
    version: (version: number) => `Version ${version}`,
    current: "Current",
    details: (plan: string, cost: string) => `${plan} · ${cost}`,
    restore: "Use this version",
    restoring: "Restoring…",
    restoreLabel: (version: number) => `Use clip version ${version}`,
    restoredHint: "The restored version goes back to review.",
    otherImage: "Made from a different image",
    compare: "Compare",
    compareLabel: (version: number) => `Compare clip version ${version}`,
    /** M37: the seed it was sampled with, and whether negative guidance (NAG) ran. */
    seed: (seed: number) => `seed ${seed}`,
    nag: "no-intruders guidance",
    nagHint: (prompt: string) => `Steered away from: ${prompt}`,
  },
  spending: {
    spent: (amount: string) => `Spent: ${amount}`,
    spentHint: "The recorded cost of every paid generation.",
    remaining: (amount: string) => `${amount} left`,
    reserved: (amount: string) => `${amount} reserved by queued work`,
    /** Recorded calls without a known price: "Spent: $1.20 (+ Voice Design, price unknown)". */
    unknownPrice: (kinds: string) => `(+ ${kinds}, price unknown)`,
    unknownPriceHint: "These calls were made and may be billed, but their price is not published.",
    kinds: {
      text: "Text",
      image: "Images",
      tts: "Speech",
      video: "Video",
      voice_design: "Voice Design",
      music: "Music",
      ambience: "Clip sound",
    } satisfies Record<CostKind, string>,
    loadError: "Couldn't load spending.",
  },
  projectSettings: {
    title: "Project settings",
    intro: "Applies to images, voices, and clips made from now on.",
  },
  kitText: {
    label: "Allow numbers and names on clothing",
    hint: "For football and other sports: shirt numbers and names may appear in the images. Applies to images made from now on.",
  },
  qualityMode: {
    legend: "Quality",
    label: "Quality mode",
    hint: "An image the check finds a major problem in is fixed once automatically, and a voice that drifts is redone once. Each costs a new generation. The checks run either way.",
    candidatesLabel: "Two candidates per image",
    candidatesHint:
      "Each image is drawn twice and the one with fewer problems is kept; the other stays in the history. Images cost twice as much. Needs quality mode.",
    price: (percent: number) =>
      `Adds at most +${percent} % to a scene, and only when every image needs a fix and every voice a redo.`,
    candidatesPrice: (percent: number) => `With two candidates: at most +${percent} %.`,
    priceFree: "Free with the test engines.",
    summaryOn: "Quality mode: on",
    summaryOff: "Quality mode: off",
  },
  autoClips: {
    label: "Start clips as soon as a scene's image and voice are approved",
    hint: "Each clip is paid as usual; you can still regenerate or approve it.",
    left: (amount: string) => `Left for automatic clips: ${amount}`,
    confirmTitle: "Start clips early?",
    confirmBody: (amount: string) =>
      `Up to ${amount} for the clips still missing. A scene's clip starts once its image and voice are approved, and never past this total.`,
    confirm: "Turn on",
    seriesLabel: "Start clips as soon as a scene's image and voice are approved",
    seriesHint: (price: string) =>
      `Every episode. A minute of clip costs about ${price}; the series spending limit applies.`,
    chip: "Clips start early",
  },
  advancedSettings: {
    title: "Advanced",
    projectHint: "Voice provider, narration style, resolution, mouths, clip sound, quality mode",
    seriesHint: "Voice provider, resolution, mouths, clip sound, quality mode, spending limit",
  },
  videoSettings: {
    legend: "Animation",
    resolution: "Resolution",
    resolutionHint:
      "The size of the final video. AI clips are made at 720p (lip-sync at 480p) and scaled to it.",
    resolutions: { "720p": "720p", "1080p": "1080p" },
    resolutionSizes: { "720p": "1280 × 720", "1080p": "1920 × 1080" },
    priceLoading: "…",
    mouthMotion: "Mouths while speaking",
    mouthMotions: {
      talking: "Talking: speakers move their mouths (not lip-synced)",
      closed: "Closed: nobody moves their mouth",
    },
    mouthLine: "Lips move, not in sync; use lip-sync for speech.",
    spendingLimit: "Spending limit (credits)",
    spendingLimitHint:
      "Optional. Paid work of the series (designs, voices, scripts, images, audio, clips) past it is refused. Empty: no limit.",
    spendingLimitInvalid: "Enter a whole number of credits, like 2500, or leave it empty.",
    engine: "AI video engine",
    engineHint:
      "AI clips run on the studio's own GPUs: the price is estimated from the GPU time a clip takes, and each clip's real GPU time is recorded. Camera moves and your own clips are free; for dialogue, choose lip-sync on a scene.",
    engines: { runpod_wan: "Wan 2.2", placeholder: "Test mode" },
    engineFree: "Free placeholder clips (a slow zoom over each image)",
    computePrice: (price: string) => `≈ ${price} a minute of clip (GPU time)`,
    engineBlocked: {
      not_allowed:
        "AI video is not available for your account. Camera moves and your own clips still work.",
      not_configured: "AI video is not set up on this server.",
    },
  },
  home: {
    /** M45: the first visit (no projects yet), with Zoe saying hello. */
    welcome: {
      title: "Welcome to Zoetale",
      body: "Start with a topic or your own words. Zoetale makes the video one stage at a time, and you approve each one.",
      action: "Make your first video",
    },
    unstableNetworkTitle: "Your connection to Gemini / R2 looks unstable",
    unstableNetwork: (count: number) =>
      `${count} jobs failed with network errors within a minute. Nothing was made or charged; check your connection and try them again.`,
    newSeries: "New series",
    needsYou: "Needs you",
    tiles: {
      review: "Waiting for review",
      running: "Running",
      stale: "Stale",
      failed: "Failed",
    },
    projects: "Projects",
    filter: "Filter",
    filters: {
      all: "All",
      inProgress: "In progress",
      completed: "Completed",
      stale: "Stale",
      failed: "Failed",
    },
    recentEvents: "Recent events",
    eventsEmpty: "No events yet.",
    eventCount: (count: number) => `${count} events`,
    fixedSince: "Fixed since: it no longer needs you.",
    loading: "Loading projects…",
    voiceReplaced: (name: string) => `Voice replaced: ${name}`,
    view: "View",
    table: "Table",
    cards: "Cards",
    columns: {
      thumbnail: "Image",
      title: "Name",
      series: "Series",
      stage: "Stage",
      scenes: "Scenes",
      spent: "Spent",
      updated: "Updated",
    },
    episodeOf: (series: string, number: number) => `${series} · E${number}`,
    stageWaiting: (stage: string) => `${stage} · review`,
    empty: "No projects yet. Start one below.",
    emptyFilter: "No project matches this filter.",
    viewAll: "All projects",
    quickStart: "Quick start",
    starts: {
      narration: { title: "Narration video", description: "From a topic to a video" },
      episode: { title: "Series episode", description: "Characters speaking dialogue" },
      ownScript: { title: "Own script", description: "Pasted on the Script page, word for word" },
      shorts: { title: "Cut a Short", description: "9:16 from a finished video" },
      shortsUnavailable: "Needs a finished video first",
    },
    activity: "Activity",
  },
  reviewQueue: {
    title: "Waiting for you",
    intro: "What needs your review, across projects and episodes.",
    open: (title: string) => `Review “${title}”`,
  },
  seriesList: {
    title: "Series",
    intro:
      "Shows, channels, and campaigns: a shared look, optional recurring characters, and episodes.",
    empty:
      "No series yet. A series holds the look, the characters, and the episodes of a show, a channel, or an ad campaign.",
    emptyTitle: "Create your first series",
    emptyBody: "Build a shared world for characters and episodes.",
    characterCount: (count: number) => (count === 1 ? "1 character" : `${count} characters`),
  },
  newSeries: {
    title: "New series",
    intro:
      "The standards every episode inherits. Language and aspect ratio are fixed once the first character design exists.",
    submit: "Create series",
    submitting: "Creating…",
  },
  seriesFields: {
    title: "Title",
    worldDescription: "World and setting",
    worldDescriptionHint: "Where and when the show takes place. The script writer uses it.",
    tone: "Tone",
    toneHint: "E.g. “warm, funny”.",
    targetAudience: "Target audience",
    targetAudienceHint: "E.g. “children 4–7” or “small business owners”.",
    language: "Language",
    aspectRatio: "Aspect ratio",
    locked: "Fixed: character designs or episode scenes already exist.",
    stylePrompt: "Visual style",
    stylePromptHint:
      "Applied to every character design and scene image, e.g. “clean product photography, soft daylight” or “flat 2D illustration, bold outlines”.",
    narratorVoice: "Narrator voice",
    narrationStyle: "Narration style",
    targetDuration: "Episode length (seconds)",
    targetDurationHint: "The default for new episodes; about 10 seconds per scene.",
    subtitles: "Burn in subtitles by default",
    subtitlesHint: "The default of the Render page's option for every episode.",
    validation: {
      titleRequired: "Enter a title.",
      tooLong: (max: number) => `Keep it under ${max} characters.`,
      voiceRequired: "Choose a narrator voice.",
      durationRange: (min: number, max: number) =>
        `Enter a whole number of seconds between ${min} and ${max}.`,
    },
  },
  series: {
    allSeries: "All series",
    tabsLabel: "Series sections",
    tabs: {
      episodes: "Episodes",
      characters: "Characters",
      locations: "Locations",
      music: "Music",
      export: "Export",
      settings: "Settings",
    },
    episodeCount: (count: number) => (count === 1 ? "1 episode" : `${count} episodes`),
    languageAndRatio: (language: string, ratio: string) => `${language} · ${ratio}`,
  },
  music: {
    heading: "Music",
    intro:
      "The series' music: an intro before the first scene, a background bed under the scenes, and an outro after the last. Episodes play the series' picks unless they choose their own.",
    defaultsTitle: "Music of every episode",
    defaultsIntro:
      "Pick approved tracks. Changing them makes the final video of episodes in progress draft; completed episodes keep theirs.",
    roles: { intro: "Intro", bed: "Background bed", outro: "Outro" },
    roleHints: {
      intro: (seconds: number) =>
        `Plays before the first scene over a title card (series and episode), at most ${seconds} s.`,
      bed: "Loops under the scenes (with a crossfade at the seam), quieter while anyone speaks.",
      outro: (seconds: number) =>
        `Plays after the last scene over a title card, at most ${seconds} s.`,
    },
    none: "None",
    introOutro: "Play the intro and outro as title-card segments",
    introOutroHint: "Off: episodes play only the background bed.",
    saveDefaults: "Save music",
    saved: "Music saved.",
    libraryTitle: "Library",
    empty: "No tracks yet. Upload one or generate one.",
    source: { upload: "Uploaded", generated: "Generated" },
    isDefault: "Series default",
    approve: "Approve",
    delete: "Delete",
    deleteLabel: (title: string) => `Delete ${title}`,
    deleteTitle: "Delete this track?",
    deleteBody: "Its file is deleted. Tracks the series or an episode plays cannot be deleted.",
    playerLabel: (title: string) => `Listen to ${title}`,
    checking: "Checking the file…",
    generating: "Generating…",
    failed: (reason: string | null) => reason ?? "It could not be made.",
    rightsConfirmed: "Rights confirmed at upload",
    uploadTitle: "Upload a track",
    fileLabel: "File",
    fileHint: (limit: string) => `MP3, WAV, or M4A, at most ${limit} and 10 minutes.`,
    roleLabel: "Role",
    titleLabel: "Title",
    rights:
      "I hold the rights to use this music in my videos (I made it, licensed it, or it is free to use).",
    upload: "Upload",
    uploading: "Uploading…",
    generateTitle: "Generate a track",
    generateIntro:
      "Generated with Lyria (Google). Always instrumental: no vocals, no lyrics. Each generation is paid; a new one costs the full price again.",
    promptLabel: "What it sounds like",
    promptPlaceholder: "gentle ukulele and soft percussion, cheerful",
    generate: (price: string) => `Generate (${price})`,
    free: "free",
    unavailable: (reason: string) => `Music cannot be generated: ${reason}`,
    episodeTitle: "Music",
    episodeIntro: "What this episode plays for music. Changing it makes the final video draft.",
    projectIntro:
      "Music for this video: pick an intro, a background bed, and an outro from its own tracks. Changing it makes the final video draft.",
    projectLibraryTitle: "This video's music",
    projectLibraryIntro:
      "Upload tracks you hold the rights to, or generate instrumentals. Approve a track to pick it.",
    manageProjectMusic: "Upload or generate tracks on the Music page",
    episodeUsesSeries: "Episodes take their music from the series' Music tab.",
    modes: {
      series: "The series' music",
      off: "No music",
      custom: "Its own picks",
    },
    playing: (role: string, title: string) => `${role}: ${title}`,
    playingNothing: "No music plays.",
    saveEpisode: "Save music",
    noLibrary: "The series has no approved tracks yet. Add them on the series' Music page.",
  },
  export: {
    heading: "Export",
    intro:
      "Download every completed episode, or join chosen episodes into one video. Nothing here is paid: everything is made with ffmpeg on the server.",
    zipTitle: "All completed episodes (ZIP)",
    zipIntro:
      "One MP4 and one subtitle file (.srt) per completed episode, named by episode number and title. The ZIP is kept for 24 hours.",
    zipCount: (count: number) =>
      count === 1 ? "1 completed episode" : `${count} completed episodes`,
    zipNone: "No episode is completed yet. Approve an episode's final video to export it.",
    zipStart: "Make ZIP",
    zipAgain: "Make a new ZIP",
    zipMaking: "Making the ZIP…",
    zipProgressLabel: "ZIP progress",
    zipReady: (fileName: string, size: string) => `${fileName} · ${size}`,
    zipDownload: "Download ZIP",
    zipExpired: "The last ZIP was deleted after 24 hours. Make a new one.",
    zipFailed: "The last ZIP could not be made.",
    compilationsTitle: "Compilations",
    compilationsIntro:
      "Pick completed episodes, put them in order, and render them as one video, with an optional title card before each episode.",
    compilationsEmpty: "No compilations yet.",
    newCompilation: "New compilation",
    create: "Create compilation",
    creating: "Creating…",
    titleLabel: "Title",
    titlePlaceholder: "Season 1",
    episodesLabel: "Episodes",
    episodesHint: "Only completed episodes can be added. Drag them, or use the arrows, to reorder.",
    noCompletedEpisodes: "Complete an episode first: only completed episodes can be compiled.",
    episodeNumber: (number: number) => `Episode ${number}`,
    orderLabel: "Order",
    moveUp: (title: string) => `Move ${title} up`,
    moveDown: (title: string) => `Move ${title} down`,
    remove: (title: string) => `Remove ${title}`,
    addLabel: "Add episodes",
    titleCards: "Title cards",
    titleCardsHint:
      "A card before each episode with its number in the series, e.g. “Episode 2: Title”, in the series language, over the first style image (blurred) or a dark background.",
    titleCardSeconds: "Seconds per card",
    audioNote: "The compilation's sound is normalized to the same loudness as every episode.",
    edit: "Edit",
    saveChanges: "Save changes",
    changesMakeDraft:
      "Changing the episodes, their order, or the title cards makes the current video draft.",
    notCompleted: "Not completed",
    notReadyToRender:
      "An episode in it is no longer completed. Complete it again, or remove it, to render.",
    render: "Render compilation",
    renderAgain: "Render again",
    rendering: "Rendering the compilation…",
    renderingBody: "You can leave this page; rendering continues.",
    progressLabel: "Compilation render progress",
    queued: "Waiting to start…",
    approve: "Approve",
    approved: "Approved",
    download: "Download",
    playerLabel: (title: string) => `Compilation video: ${title}`,
    version: (version: number) => `Version ${version}`,
    failed: "The render failed.",
    deleteLabel: (title: string) => `Delete ${title}`,
    deleteTitle: "Delete this compilation?",
    deleteBody: "Its rendered videos are deleted too. The episodes are not changed.",
    episodeCount: (count: number) => (count === 1 ? "1 episode" : `${count} episodes`),
  },
  setup: {
    title: "Set up your series",
    label: "Setup steps",
    steps: {
      settings: "Settings",
      characters: "Characters",
      episodes: "Episodes",
    },
    settingsDone: "The look is defined.",
    settingsTodo: "Describe the visual style or upload style images.",
    charactersDone: (ready: number) =>
      ready === 1 ? "1 character is ready." : `${ready} characters are ready.`,
    charactersTodo:
      "Optional: recurring characters with their own look and voice. Without them, the narrator speaks.",
    episodesDone: (count: number) =>
      count === 1 ? "1 episode created." : `${count} episodes created.`,
    episodesTodo: "Create the first episode, with ready characters or with the narrator only.",
    done: "Done",
    todo: "To do",
    open: (step: string) => `Open ${step}`,
  },
  settings: {
    standardsTitle: "Standards",
    standardsIntro:
      "Every episode inherits these. Changes apply to generations started afterwards; nothing is regenerated automatically.",
    save: "Save standards",
    saving: "Saving…",
    saved: "Standards saved.",
    voiceTitle: "Narrator and voices",
    voiceIntro:
      "Character voices and the narrator use this provider. A new provider gives each character whose voice it lacks a default voice of it; every replacement is listed.",
    designedVoices: (count: number, max: number) => `Designed voices: ${count} / ${max}`,
    designedVoicesHint: (max: number) =>
      `Voices designed for characters and stored on Google: open candidates, voices in use, and released ones not deleted yet. Google keeps at most ${max} per project; unused ones are deleted automatically.`,
    designedVoicesUnavailable: (reason: string) => `Voice Design is not available: ${reason}`,
    dangerTitle: "Delete series",
    dangerBody:
      "Deletes the series with every episode, character, image, audio file, and video. This can't be undone.",
    deleteButton: "Delete series",
    deleteTitle: "Delete this series?",
    deleteBody: (title: string, episodes: number) =>
      `“${title}” is deleted with ${episodes === 1 ? "its episode" : `its ${episodes} episodes`}, every character, and all of their files. This can't be undone.`,
  },
  locations: {
    intro:
      "Places the show keeps coming back to: the kitchen, the harbor, the school yard. A scene set in a location gets its image as a reference, so the place looks the same in every episode.",
    empty:
      "No locations yet. Upload an image here, or save an approved scene image as a location on an episode's Storyboard page.",
    listTitle: "Locations",
    count: (count: number, max: number) => `Locations: ${count} / ${max}`,
    addTitle: "New location",
    file: "Image",
    fileHint: "PNG, JPEG, or WEBP, at most 10 MB.",
    name: "Name",
    description: "What it looks like (English)",
    descriptionHint: "Sent with every scene image set here. English gives the best images.",
    add: "Add location",
    adding: "Adding…",
    full: (max: number) => `A series has at most ${max} locations.`,
    alt: (name: string) => `Location: ${name}`,
    edit: "Edit",
    editLabel: (name: string) => `Edit “${name}”`,
    editHint: "Changes apply to scene images generated afterwards.",
    save: "Save",
    saving: "Saving…",
    cancel: "Cancel",
    remove: "Delete",
    removeLabel: (name: string) => `Delete “${name}”`,
    removeTitle: (name: string) => `Delete “${name}”?`,
    removeBody:
      "Its image is deleted too. A location a scene is set in can't be deleted: choose another location for that scene first.",
    removeConfirm: "Delete location",
    noDescription: "No description",
    sceneLabel: "Location",
    noLocation: "No location",
    sceneHint:
      "The location's image is sent as a reference. Changing it sends the image back to draft.",
    manage: "Manage locations",
    saveFromScene: "Save as location",
    saveFromSceneTitle: "Save this image as a location",
    saveFromSceneHint: "The image becomes the reference for every scene set in this place.",
    saved: (name: string) => `“${name}” is saved as a location.`,
  },
  styleImages: {
    title: "Style reference images",
    intro: (max: number) =>
      `Up to ${max} images that show the look (PNG, JPEG, or WEBP, at most 10 MB each). They are sent with every character design and scene image.`,
    add: "Upload image",
    uploading: "Uploading…",
    remove: (position: number) => `Remove style image ${position}`,
    alt: (position: number) => `Style reference ${position}`,
    full: (max: number) => `The series has the maximum of ${max} style images.`,
    uploadFailedTitle: (fileName: string) => `“${fileName}” wasn't uploaded`,
    tooLarge: "The file is larger than 10 MB. Use a smaller image.",
    wrongType: "Only PNG, JPEG, and WEBP images can be used.",
    empty: "No style images yet.",
  },
  library: {
    title: "Character library",
    intro:
      "Your own characters, kept outside any series. Design them once, then copy them into any series: drawn again in that show's style, or kept as they look here.",
    start: "Start my library",
    starting: "Starting…",
    emptyIntro:
      "Your library is empty. Start it to design characters you can reuse in every series.",
    limit: (max: number) => `Your library holds at most ${max} characters.`,
    stylePrompt: "Style",
    stylePromptHint:
      "How this character is drawn here, e.g. “flat 2D cartoon, bold outlines”. A series draws its copy in its own style.",
    back: "All library characters",
    addFromLibrary: "Add from library",
    addFromLibraryTitle: "Add a character from your library",
    addFromLibraryIntro: "A copy joins this series: changing it never changes the library.",
    noLibraryCharacters: "Your library has no character with an approved main design yet.",
    openLibrary: "Open the library",
    notApproved: "Main design not approved",
    pick: (name: string) => `Choose ${name}`,
    look: "Look in this series",
    lookSeriesStyle: "Draw it in this series' style",
    lookSeriesStyleHint:
      "A new main design from the library views (1 image, paid), then the turnaround as usual.",
    lookLibrary: "Keep the library look",
    lookLibraryHint: "The approved library views are copied as they are, for you to approve. Free.",
    nameInSeries: "Name in this series",
    add: "Add to series",
    adding: "Adding…",
    saveToLibrary: "Save to library",
    savingToLibrary: "Saving…",
    savedToLibrary: (name: string) => `${name} is in your library now.`,
    openInLibrary: "Open in library",
    saveNeedsMain: "Approve the main design to save the character to your library.",
    changedTitle: "The library version changed",
    changedBody: (name: string) =>
      `${name} has new approved designs in your library. Update this copy? Its current designs are replaced, and the scenes that show it go back to draft.`,
    updateSeriesStyle: "Redraw from the library (1 image)",
    updateLibrary: "Use the library look",
    updating: "Updating…",
    fromLibrary: "From your library",
    usage: {
      title: "Used in",
      intro:
        "The series copies of this character and the projects that cast it. A new approved look sends the images that show it in projects in progress back to draft.",
      loading: "Loading where it is used…",
      none: "Not used in any series or project yet.",
      seriesCopies: "Series copies",
      projects: "Projects",
      copyIn: (series: string) => `In “${series}”`,
      stage: (stage: string) => `Stage: ${stage}`,
    },
  },
  photos: {
    likeness: {
      label: "Likeness",
      hint: "How the main design drawn from the photos looks. Applies to the next main design.",
      options: { stylised: "Stylised", realistic_3d: "Realistic 3D", photoreal: "Photoreal" },
    },
    fromPhotos: "From photos",
    fromPhotosTitle: "A character from photos",
    fromPhotosIntro:
      "Upload 1 to 3 photos of a person, a pet, or a toy. Gemini describes the character from them, and the main design is drawn from the photos in this style.",
    files: "Photos",
    filesHint:
      "PNG, JPEG, or WEBP, at most 10 MB each. Location and camera details are removed before they are stored.",
    filesRequired: "Choose 1 to 3 photos.",
    tooMany: "Choose at most 3 photos.",
    consent: "I have the permission of every person in these photos to use their likeness.",
    consentRequired:
      "Confirm that every person in these photos agreed to the use of their likeness.",
    lipSyncWarning:
      "With lip-sync, the character's face speaks words the person never said. Use photos of real people only with their agreement.",
    create: "Create character",
    creating: "Uploading…",
    title: "Photos",
    intro: "The main design is drawn from these photos. Generate it again after changing them.",
    add: "Add photos",
    uploading: "Uploading…",
    remove: (number: number) => `Delete photo ${number}`,
    alt: (name: string, number: number) => `Photo ${number} of ${name}`,
    useAsIs: "Use as main design",
    useAsIsHint:
      "The photo itself, fitted into the frame on white: suits photographic shows. Free.",
    describe: "Describe again",
    describing: "Describing…",
    describingNow: "Gemini is describing the character from the photos…",
    suggestion: "Suggested from the photos",
    useSuggestion: "Use this description",
    limit: "A character has at most 3 photos.",
  },
  characterList: {
    title: "Characters",
    intro:
      "Characters are designed once for the whole series: a main design, a turnaround, and a voice. Ready characters can join an episode's cast.",
    empty: "No characters yet. Add the first one to start designing.",
    add: "Add character",
    addTitle: "New character",
    adding: "Adding…",
    readySummary: (ready: number, total: number) => `${ready} of ${total} ready`,
    archivedTitle: (count: number) => `Archived (${count})`,
    archivedHint: "Archived characters stay in their episodes but can't join a new cast.",
    open: (name: string) => `Open ${name}`,
    limit: (max: number) => `A series has at most ${max} characters.`,
  },
  characterFields: {
    name: "Name",
    visualDescription: "Look",
    visualDescriptionHint:
      "In English: body, face, hair, outfit, colours. The main design is drawn from it.",
    personality: "Personality",
    personalityHint: "Optional. The script writer uses it for the character's lines.",
    nameRequired: "Enter a name.",
    lookRequired: "Describe the look.",
    narratorReserved: "“Narrator” is reserved for narrator lines.",
    voiceStyle: "Voice style",
    voiceStyleHint: "Optional. How the voice sounds, e.g. “soft, shy, slightly high”.",
  },
  characterDraft: {
    label: "Start from a name",
    hint: "Type a name or a short phrase in the series language, e.g. “Quzu” or “qara quzu”. Gemini fills in the rest to fit the series; everything stays editable.",
    placeholder: "E.g. qara quzu",
    draft: "Fill in",
    drafting: "Filling in…",
    phraseRequired: "Type a name or a short phrase first.",
    filled: "Filled in from the name. Check and edit the fields, then add the character.",
  },
  character: {
    ready: "Ready",
    notReady: "Not ready",
    archived: "Archived",
    narrator: "Narrator",
    readiness: {
      mainNotApproved: "Main design not approved",
      turnaround: (approved: number, total: number) =>
        `Turnaround: ${approved} of ${total} approved`,
      noVoice: "No valid voice",
    },
    sharesVoice: (names: string) => `Shares its voice with ${names}.`,
    sharesVoiceHint:
      "Allowed when the provider has few voices, but listeners may confuse them. Pick another voice below if you can.",
    avatarAlt: (name: string) => `${name}, main design`,
    back: "All characters",
  },
  studio: {
    detailsTitle: "Name and look",
    save: "Save",
    saving: "Saving…",
    lookChangeHint: "Changing the look sends the main design and the turnaround back to draft.",
    lookFromDesignHint:
      "Left empty, it is written from the main design once the main design is approved.",
    lookDescribing: "Writing the look from the approved main design…",
    lookConfirmTitle: "Change the look?",
    lookConfirmBody: "This sends the main design and its turnaround back to draft. Continue?",
    lookConfirm: "Continue",
    archive: "Archive",
    unarchive: "Unarchive",
    archiving: "Archiving…",
    unarchiving: "Unarchiving…",
    archivedNotice:
      "This character is archived. It stays in its episodes but can't join a new cast until it is unarchived.",
    delete: "Delete character",
    deleteTitle: "Delete this character?",
    deleteBody: (name: string) =>
      `${name} and every design version are deleted. A character that is in an episode's cast can't be deleted; archive it instead.`,
    frame: {
      seriesList: "Characters in this series",
      libraryList: "Characters in your library",
      new: "New",
      views: (approved: number, total: number) => `Views: ${approved} / ${total}`,
      tabs: {
        details: "Details",
        voice: "Voice",
        photos: "Photos",
        library: "Library",
        usage: "Used in",
      },
      libraryIntro:
        "A copy in your library can join your other series. Changing one never changes the other.",
    },
    step: (number: number) => `Step ${number}`,
    main: {
      title: "Main design",
      intro:
        "The front view, full body, neutral pose. It is the base for the turnaround and appears in every episode.",
      generate: "Generate main design (1 image)",
    },
    turnaround: {
      title: "Turnaround",
      intro:
        "Three more angles made from the approved main design. Compare them side by side: the same character, outfit, and proportions.",
      locked: "Approve the main design first: the turnaround is made from it.",
      generate: (count: number) =>
        count === 1 ? "Generate turnaround (1 image)" : `Generate turnaround (${count} images)`,
      allGenerated: "Every turnaround view exists. Regenerate a single view below if needed.",
      mainReadOnly: "Reference",
    },
    voice: {
      title: "Voice",
      intro: "The voice and delivery of every line this character speaks.",
      voiceLabel: "Voice",
      save: "Save voice",
      saving: "Saving…",
      styleLabel: "Voice style",
      styleHint: "Optional. E.g. “bright, quick, a little breathless”.",
      invalid: (provider: string) =>
        `This voice isn't one of ${provider}. Choose a voice to make the character ready.`,
      changeHint: "Changing the voice or style sends this character's line audio back to draft.",
      previewTitle: "Listen to a sample",
      previewText: "Sample text",
      previewTextHint: "Optional. Empty: a short greeting in the series language.",
      preview: "Play sample",
      previewing: "Speaking…",
      previewFailed: (reason: string | null) =>
        reason ? `The sample failed: ${reason}` : "The sample failed.",
      previewLabel: (name: string) => `Voice sample of ${name}`,
    },
  },
  voiceSuggestions: {
    title: "Suggested voices",
    intro: (provider: string) =>
      `Gemini picks the ${provider} voices that fit this character best, and each one speaks the same line in character. Listen, then choose one; the others are discarded.`,
    includeDesigned: "Also design a new voice (Voice Design, paid)",
    includeDesignedHint: "It appears under “Design a voice” and speaks the same line.",
    designUnavailable: (reason: string) => `Voice Design is not available: ${reason}`,
    suggest: "Suggest voices",
    suggestAgain: "Suggest again",
    suggesting: "Suggesting voices…",
    failed: (reason: string | null) =>
      reason ? `No voices could be suggested: ${reason}` : "No voices could be suggested.",
    designSkipped: (reason: string) => `No voice was designed: ${reason}`,
    listTitle: "Pick one",
    suggestion: (rank: number, voice: string) => `Suggestion ${rank}: ${voice}`,
    sampleLabel: (voice: string) => `Sample of ${voice}`,
    current: "Current voice",
    use: "Use this voice",
    using: "Switching…",
  },
  voiceDesign: {
    title: "Design a voice",
    intro:
      "Describe the voice. Gemini designs a new one and speaks a sample; the character keeps its voice until you choose “Use this voice”.",
    promptLabel: "Voice description",
    promptHint: "Optional. Empty: a description built from the name, personality, and look.",
    promptPlaceholder: "E.g. “a bright, quick young voice with a slight rasp”",
    design: (open: number, max: number) => `Design a voice (${open} of ${max} candidates)`,
    designing: "Designing…",
    limitReached: (max: number) =>
      `${max} designed voices are waiting. Use or discard one to design another.`,
    unavailable: (reason: string) => `Voice Design is not available: ${reason}`,
    failed: (reason: string | null) =>
      reason ? `The voice could not be designed: ${reason}` : "The voice could not be designed.",
    candidatesTitle: "Designed voices",
    candidatesEmpty: "No designed voices waiting.",
    candidate: (number: number) => `Designed voice ${number}`,
    sampleLabel: (number: number) => `Sample of designed voice ${number}`,
    sampleNotReady: "The sample is not ready yet.",
    expires: (date: string) => `Discarded automatically on ${date} if unused.`,
    use: "Use this voice",
    using: "Switching…",
    discard: "Discard",
    discarding: "Discarding…",
    current: (prompt: string) => `The current voice was designed from: “${prompt}”`,
  },
  designView: {
    names: {
      main: "Main",
      three_quarter: "Three-quarter",
      side: "Side",
      back: "Back",
    } satisfies Record<CharacterView, string>,
    alt: (name: string, view: string, version: number) =>
      `${name}, ${view} view, version ${version}`,
    empty: "Not generated yet",
    generating: "Generating…",
    failedTitle: "Generation failed",
    regenerate: "Regenerate",
    approve: "Approve",
    approving: "Approving…",
    enlarge: (name: string, view: string) => `Enlarge the ${view} view of ${name}`,
    staleHint: "Out of date: regenerate it, or restore another version.",
  },
  castPicker: {
    legend: "Cast",
    hint: (max: number) =>
      `Optional: up to ${max} ready characters. The script is written for them only; the order is the order you pick. With none, the narrator speaks every line.`,
    selectedCount: (count: number, max: number) => `${count} of ${max} selected`,
    full: (max: number) => `The cast is full (${max}).`,
    notReadyTitle: "Not ready yet",
    archivedTitle: (count: number) => `Archived characters (${count})`,
    archivedHint: "Unarchive a character in its studio to cast it.",
    position: (position: number) => `#${position}`,
    none: "No characters yet.",
  },
  episodes: {
    title: "Episodes",
    newEpisode: "New episode",
    goToCharacters: "Go to Characters",
    empty: "No episodes yet.",
    sceneCount: (count: number) => (count === 1 ? "1 scene" : `${count} scenes`),
  },
  newEpisode: {
    title: "New episode",
    intro: "An episode inherits the series' look, voices, and language.",
    back: "Episodes",
    fields: {
      title: "Title",
      synopsis: "Synopsis",
      synopsisHint: "What happens in this episode? The script writer turns it into scenes.",
      targetDuration: "Length",
      seriesDefault: (value: string) => `Series default (${value})`,
      subtitles: "Burn in subtitles",
      on: "On",
      off: "Off",
    },
    validation: {
      titleRequired: "Enter a title.",
      synopsisRequired: "Enter a synopsis.",
    },
    submit: "Create episode",
    submitting: "Creating…",
    seconds: (value: number) => `${value} s`,
  },
  episode: {
    backToSeries: (title: string) => title,
    backToSeriesLoading: "Series",
    completedTitle: "This episode is completed",
    completedBody:
      "Completed episodes are frozen: later changes to the series or its characters don't touch them. Reopen it to edit.",
    reopen: "Reopen episode",
    reopening: "Reopening…",
    reopenTitle: "Reopen this episode?",
    reopenBody:
      "The episode leaves the Completed stage. Anything that changed since it was completed (a character's look or voice) goes back to draft, and the video goes back to draft to be rendered again. Nothing is deleted.",
    reopenConfirm: "Reopen",
    reopenedNothing:
      "Reopened. Nothing changed since it was completed: render and approve the video again.",
  },
  narrationCast: {
    title: "Characters",
    formHint: (max: number) =>
      `Optional. Characters from your library that this video shows, at most ${max}. Each keeps its look in every scene that shows it.`,
    intro:
      "Characters from your library. The script writer places them in scenes; choose below each scene which ones its image shows.",
    emptyLibrary: "Your library has no characters yet. Design one there to use it in this video.",
    openLibrary: "Open the library",
    noMain: "Main design not approved",
    archived: "Archived",
    full: (max: number) => `At most ${max} characters.`,
    pick: (name: string, isPicked: boolean) =>
      isPicked ? `Remove ${name} from this video` : `Add ${name} to this video`,
    add: "Add",
    addLabel: "Character to add",
    choose: "Choose a character",
    remove: (name: string) => `Remove ${name} from this video`,
    none: "No characters: the scenes show only what their image prompts describe.",
    sceneLabel: "Shown in this scene",
    storyboardNote: "Their approved design views go with the image, at most 4 images in all.",
    storyboardFirstScene: "Scene 1's approved image goes along too, for the look.",
    lookFor: (name: string) => `How ${name} is drawn`,
    looks: {
      project_style: "In this video's style",
      library: "As in the library",
    } satisfies Record<CastLook, string>,
    lookHint:
      "“In this video's style” keeps the face, hair, body, clothes, and colours from the library but draws them in this video's style. “As in the library” keeps the library's own style.",
    lookConfirmTitle: "Change how the character is drawn?",
    lookConfirmBody: (count: number) =>
      count === 1
        ? "This sends the image of the scene that shows this character back to draft. Make it again to see the new look."
        : `This sends the images of the ${count} scenes that show this character back to draft. Make them again to see the new look.`,
    lookConfirm: "Change and send to draft",
    replaceWith: "Replace with…",
    replaceFor: (name: string) => `Replace ${name} with another character`,
    replaceConfirmTitle: (name: string, other: string) => `Replace ${name} with ${other}?`,
    replaceConfirmBody: (count: number) =>
      count === 0
        ? "The new character takes this one's place, and its name replaces the old one in every image prompt."
        : count === 1
          ? "The new character takes this one's place, and its name replaces the old one in every image prompt. The image of the scene that shows it goes back to draft."
          : `The new character takes this one's place, and its name replaces the old one in every image prompt. The images of the ${count} scenes that show it go back to draft.`,
    replaceConfirm: "Replace",
  },
  cast: {
    title: "Cast",
    intro: "Only these characters can speak or appear in this episode.",
    add: "Add to cast",
    addLabel: "Character to add",
    choose: "Choose a character",
    remove: (name: string) => `Remove ${name} from the cast`,
    noneToAdd: "Every ready character is already in the cast.",
  },
  episodeScript: {
    mergeBody:
      "The next scene's lines are added after this one's (as new lines, without audio) and its characters join this scene. The next scene and its media are deleted.",
    intro:
      "Each scene has an image prompt, the characters shown in it, and dialogue lines. Edit, reorder, and approve them.",
    emptyBody: "Generate a script from the synopsis for the episode's cast, or add scenes by hand.",
    sceneCharacters: "Shown in the image",
    sceneCharactersHint: "The first ones are the most important: they get the reference images.",
    toggleCharacter: (name: string, isShown: boolean) =>
      isShown ? `Remove ${name} from the image` : `Show ${name} in the image`,
    lines: "Dialogue",
    noLines: "No lines yet. A scene needs at least one line before it can be approved.",
    addLine: "Add line",
    newLineSpeaker: "Speaker of the new line",
    newLineText: "Text of the new line",
    newLinePlaceholder: "Write a new line…",
    addingLine: "Adding…",
    lineLimit: (max: number) => `A scene has at most ${max} lines.`,
    approveNeedsLines: "Add a line first.",
    approveNeedsSave: "Save the edited lines first.",
    addSceneHint: "The scene starts with no lines; add them after creating it.",
  },
  line: {
    speaker: (number: number) => `Line ${number} speaker`,
    text: (number: number) => `Line ${number} text`,
    style: (number: number) => `Line ${number} emotion`,
    stylePlaceholder: "Emotion, e.g. excited",
    moveUp: (number: number) => `Move line ${number} up`,
    moveDown: (number: number) => `Move line ${number} down`,
    delete: (number: number) => `Delete line ${number}`,
    textRequired: "A line can't be empty.",
    unsaved: "Unsaved",
    splitAfter: (number: number) => `Split the scene after line ${number}`,
    audioTags: (number: number) => `Line ${number} delivery tags (ElevenLabs, at most two)`,
    audioTagNames: {
      whispers: "whispers",
      laughs: "laughs",
      sighs: "sighs",
      exhales: "exhales",
      sarcastic: "sarcastic",
      curious: "curious",
      excited: "excited",
      crying: "crying",
      mischievously: "mischievously",
    } satisfies Record<AudioTag, string>,
  },
  episodeStoryboard: {
    intro:
      "One image per scene, drawn with the approved designs of the characters it shows. Approve, regenerate, or edit each one.",
    generateTitle: "Generate scene images",
    generateBody: (count: number) =>
      count === 1
        ? "1 scene has no image yet."
        : `${count} scenes have no image yet. They are generated in parallel.`,
    generateButton: (count: number) =>
      count === 1 ? "Generate 1 image" : `Generate ${count} images`,
    unreadyTitle: "Some characters are not ready",
    unreadyBody: (names: string) =>
      `${names} must have every design view approved before their scenes can get an image.`,
    referenceLimit: (budget: number, names: string) =>
      `Only ${budget} reference images fit: ${names} get no design reference in this scene.`,
    referenceCount: (count: number) =>
      count === 1 ? "1 reference view" : `${count} reference views`,
    noCharacters: "No characters shown",
  },
  episodeVoiceover: {
    intro:
      "Every line is spoken with its character's voice. Listen, approve, or regenerate each line.",
    notReached:
      "Approve every scene script and continue from the Script stage to make the dialogue audio.",
    voicesTitle: "Voices",
    voicesBody:
      "Voices belong to the series. Change them in the character studio or series settings.",
    narratorVoice: "Narrator",
    generateTitle: "Generate dialogue audio",
    generateBody: (count: number) =>
      count === 1 ? "1 line has no audio yet." : `${count} lines have no audio yet.`,
    generateButton: (count: number) =>
      count === 1 ? "Generate audio for 1 line" : `Generate audio for ${count} lines`,
    queued: (count: number) =>
      count === 1 ? "1 line is being generated." : `${count} lines are being generated.`,
    approveScene: (count: number) => (count === 1 ? "Approve 1 line" : `Approve ${count} lines`),
    scriptNeedsReview: "This scene's dialogue changed. Approve it on the Script page first.",
  },
  regenerateReason: {
    summary: "Why regenerate? (optional)",
    chosen: (reason: string) => `Why: ${reason}`,
    legend: "Why regenerate",
    codes: {
      hands: "Hands",
      face: "Face",
      wrong_motion: "Wrong motion",
      voice: "Voice",
      pronunciation: "Pronunciation",
      other: "Other",
    } satisfies Record<RegenerateReasonCode, string>,
    note: "What was wrong",
    notePlaceholder: "What was wrong (optional)",
    promptHint: "Sent with the next regeneration as a correction in its prompt.",
    speechHint: "Kept with the next regeneration; the voice itself gets no correction.",
    countsTitle: "Regenerations by reason",
    countsEmpty: "No reasons given yet.",
  },
  endFrame: {
    toggle: "End on an end frame",
    hint: "The clip ends on a second image: the scene's image edited to show how the shot ends. It costs one image, and the clip waits until you approve it.",
    endState: "End state",
    endStatePlaceholder:
      "How the shot ends, e.g. “The girl holds the cup up and smiles at the camera.”",
    endStateHint:
      "One sentence in English. Rewriting the motion prompt writes it too. A change applies to the next end frame.",
    imageAlt: (scene: number) => `End frame of scene ${scene}`,
    making: "Making the end frame…",
    stale: "Out of date: the scene's image changed. Make the end frame again.",
    make: "Make end frame",
    remake: "Make it again",
    approve: "Approve end frame",
  },
  clipReview: {
    title: "Check before approving",
    hint: "An automatic check of the clip's frames noticed this. It never makes the clip again by itself: regenerate it at the price shown, or fix the motion prompt first.",
    codes: {
      face_morph: "Face changes",
      identity_drift: "Look drifts",
      anatomy: "Hands or body",
      object_vanishes: "Something vanishes",
      motion_mismatch: "Not the asked motion",
      frozen: "Nothing moves",
      flicker: "Flicker",
      intruder: "Someone walks in",
      other: "Other",
    } satisfies Record<ClipIssueCode, string>,
    at: (seconds: string) => `at ${seconds} s`,
    frameAlt: (seconds: string) => `The clip at ${seconds} s`,
    fix: "Fix the motion prompt",
    fixing: "Fixing the prompt…",
    fixTitle: "Fix the motion prompt?",
    fixBody:
      "The motion prompt is written again to avoid what the check found. The clip goes back to draft; a new clip is paid at the price shown.",
    skipped: "Not checked automatically: it would pass the series spending limit.",
    reframe: "Reframe the image closer (chest-up) and regenerate.",
    intruder: {
      title: (seconds: string) => `Someone walks in at ${seconds} s`,
      body: "Choose what to do about it:",
      cleanPart: "Use the clean part",
      cleanPartHint: (seconds: string) =>
        `A new version keeps the first ${seconds} s; the render slows it to the scene.`,
      regenerate: "Regenerate with a new seed",
      camera: "Camera move",
      cameraHint: "A slow move over the approved image: nobody can walk in.",
      endFrame: "End on a clean frame",
      endFrameHint: "Turns the end frame on: the clip ends on the scene's image, edited.",
      repairSkipped: {
        budget: "Not repaired automatically: it would pass the series spending limit.",
        blocked: "Not repaired automatically: the scene could not change at that moment.",
      },
      fallback:
        "The automatic repair had someone walk in too. Use the free camera move for this scene.",
    },
  },
  speechReview: {
    title: "Listen before approving",
    hint: "An automatic check noticed this. Listen; approving is up to you.",
    pitch: (median: number, reference: number, percent: number) =>
      `The voice sounds different: ${median} Hz here, ${reference} Hz in the other approved speech (${percent} % apart).`,
    cutOff: "The speech stops before the end of the text.",
    skipped: (words: string) => `Not heard: ${words}`,
    misread: (pairs: string) => `Heard differently: ${pairs}`,
    misheardNames: (pairs: string) =>
      `Names heard differently by the check: ${pairs}. The check may mishear names, so they are not counted; listen yourself.`,
    extra: (words: string) => `Not in the text: ${words}`,
    redone: "Redone automatically",
    redoneHint:
      "Quality mode spoke this again once because the check found a problem. The first take is in the history.",
    keptOriginal: "Kept over the automatic redo",
    keptOriginalHint:
      "The automatic redo was no better, so this take is back; the redo is in the history.",
    redoSkipped: {
      budget: "Not redone automatically: it would pass the series spending limit.",
      blocked: "Not redone automatically: the scenes could not change at that moment.",
    },
  },
  lineAudio: {
    empty: "No audio yet",
    generating: "Generating…",
    failed: (reason: string | null) => reason ?? "Audio generation failed.",
    regenerate: "Regenerate",
    approve: "Approve",
    approving: "Approving…",
    player: (name: string, number: number) => `${name}, line ${number}`,
    staleHint: "Out of date: regenerate it.",
  },
  dialoguePlayAll: {
    title: "Listen to the whole episode",
    body: "Plays every line in order, with the pauses the video will have between lines and speakers.",
    trackCount: (playable: number, total: number) =>
      playable === total ? `${total} lines` : `${playable} of ${total} lines have audio`,
    nowPlaying: (speaker: string, scene: number) => `${speaker} · scene ${scene}`,
    next: "Next line",
    finished: "Finished playing the episode.",
  },
  voiceReplacements: {
    title: "Voices were replaced",
    reasons: {
      edge_tts_removed:
        "Microsoft Edge TTS was removed, so these voices were replaced with Gemini voices. Audio made with the old voices went back to draft; completed videos are kept.",
      api_key_changed:
        "These designed voices live in another Google project than your current Gemini key, so they were replaced with prebuilt voices. Audio made with the old voices went back to draft; completed videos are kept.",
      tts_provider_changed:
        "The voice provider changed, so these voices were replaced with voices of the new provider. Audio made with the old voices went back to draft; completed videos are kept.",
      platform_key:
        "Zoetale now pays for every generation, and these designed voices were made with your own Gemini key, which Zoetale cannot use. They were replaced with prebuilt voices. Audio made with the old voices went back to draft; completed videos are kept.",
    } satisfies Record<VoiceReplacementReason, string>,
    narrator: "Narrator",
    dismiss: "Got it",
    dismissing: "Dismissing…",
  },
  invalidations: {
    title: "Some items need review again",
    voiceReplaced: (name: string, previous: string, next: string) =>
      `${name}: ${previous} → ${next}`,
    itemType: {
      scene_script: "Scene script",
      image: "Image",
      audio: "Audio",
      render: "Final video",
      project_stage: "Project stage",
      character_design: "Character design",
      line_audio: "Line audio",
      character: "Character",
      clip: "Video clip",
      compilation_render: "Compilation video",
      end_frame: "End frame",
    } satisfies Record<InvalidationRead["item_type"], string>,
    reason: {
      narration_edited: "narration was edited",
      image_prompt_edited: "image prompt was edited",
      scenes_changed: "scenes were added, removed, or reordered",
      image_changed: "an image changed",
      audio_changed: "an audio track changed",
      upstream_incomplete: "an earlier stage is no longer complete",
      voice_changed: "the voice or its style changed",
      line_edited: "a dialogue line was edited",
      line_style_edited: "a line's emotion was edited",
      lines_changed: "dialogue lines were added, removed, or reordered",
      scene_characters_edited: "the scene's characters changed",
      character_visual_edited: "a character's look was edited",
      character_design_changed: "a character's design changed",
      character_renamed: "a character was renamed",
      changed_since_completed: "it changed since the episode was completed",
      motion_prompt_edited: "the motion prompt was edited",
      clip_changed: "a video clip changed",
      audio_duration_changed: "the new audio is longer than the clip covers",
      episode_changed: "an episode in it was reopened or deleted",
      compilation_edited: "its episodes, their order, or its title cards changed",
      ambience_changed: "the clip's own sound under the voices changed",
      music_changed: "the music it plays changed",
      regions_changed: "the characters' boxes on the image changed",
      subject_changed: "a recurring subject it shows changed",
      end_frame_changed: "its end frame was switched on or off",
      cast_look_changed: "how a character it shows is drawn changed",
      cast_replaced: "a character it shows was replaced by another",
      pronunciation_changed: "a word it says was added to or changed in the pronunciation list",
      background_crowd_changed: "the crowd in the background was switched on or off",
    } satisfies Record<InvalidationReason, string>,
  },
  nav: {
    characters: "Characters",
    studio: "Studio",
    projects: "Projects",
    series: "Series",
    account: "Account",
    newProject: "New project",
    newSeries: "New series",
    workspace: "Workspace",
    create: "Create",
    home: "Home",
    locations: "Locations",
    music: "Music",
    reviewQueue: "Review queue",
    reviewQueueWaiting: (count: number) => `Review queue: ${count} waiting`,
    settings: "Settings",
    accountMenu: "Account and settings",
    newVideo: "New video",
    adminPanel: "Admin panel",
  },
  shell: {
    search: "Search or type a command",
    searchShortcutMac: "⌘K",
    searchShortcutOther: "Ctrl K",
    running: (count: number) => `${count} running`,
    nothingRunning: "Idle",
    jobsTitle: "Running jobs",
    jobsEmpty: "Nothing is generating right now.",
    spentLoading: "Spent …",
    spentUnknown: "Voice Design calls have no published price and are not included.",
    settingsTitle: "Settings",
    signedInAs: "Signed in as",
  },
  commands: {
    label: "Commands",
    placeholder: "Type a command or a project name",
    empty: "No command matches.",
    groups: {
      actions: "Actions",
      project: "This project",
      go: "Go to",
      create: "Create",
      recent: "Recent projects",
      appearance: "Appearance",
    },
    themeTo: (theme: string) => `Theme: ${theme}`,
    densityTo: (density: string) => `Density: ${density}`,
    languageTo: (language: string) => `Language: ${language}`,
    goToStage: (stage: string) => `Go to ${stage}`,
    goToScene: (number: number) => `Go to scene ${number}`,
    generateMissingClips: "Generate the missing clips",
    regenerateAllClips: "Regenerate every clip",
    hint: "↑ ↓ to move · Enter to open · Esc to close",
  },
  locationsIndex: {
    title: "Locations",
    intro: "Locations belong to a series: the places its episodes come back to. Pick a series.",
    empty: "No series yet. Locations are kept per series.",
    open: (title: string) => `Locations of “${title}”`,
  },
  musicIndex: {
    title: "Music",
    intro:
      "Each series keeps its own music library (intro, background, outro). A narration project's music is on its Render page.",
    empty: "No series yet. Music is kept per series.",
    open: (title: string) => `Music of “${title}”`,
  },
  reviewPage: {
    title: "Review queue",
    intro: "Everything waiting for your approval, across narration projects and episodes.",
    empty: "Nothing waits for review.",
  },
  notifications: {
    enable: "Notify me when it's done",
    enabled: "You'll get a notification when it's done.",
    done: {
      generate_clip: "Your clips are ready to review.",
      render_video: "Your video has finished rendering.",
      render_compilation: "Your compilation has finished rendering.",
      export_series_zip: "Your ZIP export is ready.",
      generate_music: "Your music track is ready to review.",
    } satisfies Record<NotifiedJobType, string>,
  },
  inbox: {
    bell: "Notifications",
    bellUnread: (count: number) => `Notifications, ${count} unread`,
    title: "Notifications",
    markAllRead: "Mark all as read",
    empty: "Nothing new. Updates about your videos and credits show up here.",
    loadError: "Notifications could not be loaded.",
    unread: "Unread",
    gotIt: "Got it",
    videoReady: {
      title: "Your video is ready",
      body: (title: string) => `“${title}” has finished rendering.`,
      link: "Watch it",
    },
    compilationReady: {
      title: "Your compilation is ready",
      body: (title: string) => `“${title}” has finished rendering.`,
      link: "Watch it",
    },
    exportReady: {
      title: "Your ZIP export is ready",
      body: (title: string) => `The episodes of “${title}” can be downloaded for 24 hours.`,
      link: "Download",
    },
    workPaused: {
      title: "Work paused for credits",
      body: (count: number, title: string) =>
        count === 1
          ? `1 clip for “${title}” waits for credits.`
          : `${count} clips for “${title}” wait for credits.`,
      link: "Add credits",
    },
    creditsReturned: {
      title: "Credits returned",
      body: (count: number, title: string) =>
        count === 1
          ? `One item for “${title}” did not finish because of a problem on our side, so its credits came back.`
          : `${count} items for “${title}” did not finish because of a problem on our side, so their credits came back.`,
      link: "Open",
    },
    creditsGifted: {
      title: "Credits added",
      bodyGift: (name: string) => `A gift: “${name}”. The credits are in your balance now.`,
      bodyTeam: "The Zoetale team added credits to your balance.",
      link: "See your credits",
    },
    creditsRemoved: {
      title: "Unused credits removed",
      bodyPlan: (name: string) =>
        `Your payment for the “${name}” plan was refunded, so the unused credits of that billing period were removed.`,
      bodyPack: (name: string) =>
        `Your payment for the “${name}” pack was refunded, so its unused credits were removed.`,
      body: "A payment was refunded, so its unused credits were removed.",
      link: "See your credits",
    },
    balanceLow: {
      title: "Your credits are running low",
      body: "Add credits so your work keeps going.",
      link: "Add credits",
    },
  },
  accountJobs: {
    activeTitle: "Running and queued",
    recentTitle: "Recently finished",
    recentEmpty: "Nothing has finished yet.",
    queuePosition: (position: number) => `Queue: ${position}`,
    waitingProvider: "Generating with the provider",
    waitingRetry: "Waiting to retry",
    etaUnderMinute: "< 1 min",
    etaMinutes: (minutes: number) => `≈ ${minutes} min`,
    etaHours: (hours: number) => `≈ ${hours} h`,
    clipStates: {
      waiting_for_slot: "Waiting for a slot",
      in_queue: "In RunPod queue",
      running: "Running",
    },
    elapsed: (time: string) => `${time} so far`,
    left: (eta: string) => `${eta} left`,
    clipsLeft: (eta: string) => `Clips: ${eta} left`,
    reserved: (amount: string) => `${amount} reserved`,
    library: "Character library",
    account: "Your account",
    noCancel: "A job that has started cannot be cancelled from here.",
  },
  accountSpend: {
    title: "Spending",
    thisMonth: "This month",
    spentThisMonth: (amount: string) => `${amount} this month`,
    byKind: "By kind",
    lastMonths: (count: number) => `Last ${count} months`,
    tableCaption: "Spending per month",
    month: "Month",
    spent: "Spent",
    monthValue: (month: string, amount: string) => `${month}: ${amount}`,
    nothingThisMonth: "Nothing spent this month.",
    note: "Recorded costs of your paid generations, per calendar month (UTC).",
  },
  shortcuts: {
    title: "Keyboard shortcuts",
    intro: "Review scene by scene without the mouse.",
    open: "Keyboard shortcuts",
    nextScene: "Next scene",
    previousScene: "Previous scene",
    approve: "Approve the focused scene",
    help: "Show these shortcuts",
    close: "Close",
    noPaidShortcuts: "Regenerating costs money, so it has no shortcut.",
    regenerate: "Regenerate the selected clip",
    playPause: "Play or pause the clip",
    paidAsks: "Regenerating costs money: R always asks first and shows the price.",
    approveSelected: "Approve the selected scene",
    approveScene: "Approve the selected scene's waiting lines",
    rewrite: "Open the selected scene's rewrite",
    regenerateImage: "Regenerate the image (asks first)",
    regenerateAudio: "Regenerate the audio (asks first)",
    playAudio: "Play or pause the audio",
    playPreview: "Play or pause the preview",
    rewriteFree: "R only opens the rewrite form: nothing is sent until you ask for it.",
    regenerateAsks: "Regenerating is paid: R always asks first.",
  },
  workspace: {
    scenesTitle: "Scenes",
    sceneListLabel: "Scenes of the project",
    collapseScenes: "Collapse the scene list",
    expandScenes: "Expand the scene list",
    stageActions: "Animation actions",
    inspectorLabel: "Selected scene",
    tabsLabel: "Scene details",
    tabs: {
      clip: "Clip",
      audio: "Audio",
      versions: "Versions",
      notes: "Notes",
      scene: "Scene",
      rewrite: "Rewrite",
      assistant: "Assistant",
      image: "Image",
      voice: "Voice",
      render: "Render",
      publish: "Publish",
      shorts: "Shorts",
      dub: "Dub",
      more: "More",
      moreSections: "More sections",
    },
    actions: {
      script: "Script actions",
      storyboard: "Storyboard actions",
      voiceover: "Voiceover actions",
      render: "Render actions",
    },
    keysHints: {
      script: "A approve · R rewrite · J/K scene · ? keys",
      storyboard: "A approve · R regenerate · J/K scene · ? keys",
      voiceover: "A approve · R regenerate · J/K scene · Space play · ? keys",
      episodeVoiceover: "A approve scene · J/K scene · Space play · ? keys",
      render: "J/K scene · Space play · ? keys",
    },
    wordCount: (count: number) => (count === 1 ? "1 word" : `${count} words`),
    sceneCount: (count: number) => (count === 1 ? "1 scene" : `${count} scenes`),
    scriptSummary: (scenes: string, words: string) => `${scenes} · ${words}`,
    sceneActions: "Scene actions",
    lineCount: (count: number) => (count === 1 ? "1 line" : `${count} lines`),
    splitAtCaret:
      "To split the scene, put the cursor in the narration where the new scene should start.",
    rewriteNeedsText: "A rewrite can be suggested once the scene has text.",
    noImage: "No image",
    noAudio: "No audio",
    imageRegenerateTitle: (scene: number) => `Regenerate the image of scene ${scene}?`,
    imageRegenerateBody:
      "A new image version is made with the image model (paid in credits). The current image stays in the version history.",
    audioRegenerateTitle: (scene: number) => `Regenerate the audio of scene ${scene}?`,
    audioRegenerateBody:
      "A new audio version is spoken with the voice (with a real voice engine, a paid call). The current audio stays in the version history.",
    regenerate: "Regenerate",
    enlargeImage: "Open the image large",
    charactersShown: "Characters shown",
    previewTitle: "Whole video, as the render will cut it",
    renderTitle: "Final video",
    noRender: "No render yet: the Render tab makes one.",
    previewAtScene: (scene: number) => `The preview starts at scene ${scene}.`,
    needsRender: "Available once the video is rendered and finished.",
    sceneTitle: (scene: number) => `S${scene}`,
    noSpeech: "No speech yet",
    noClip: "No clip",
    staleLabel: "Stale",
    lanesLabel: "Timeline of the project (read only)",
    lanes: { video: "Video", ambience: "Ambience", subtitles: "Subtitles", music: "Music" },
    noAmbience: "The ambience settings appear once the clip is made.",
    speech: "Speech",
    notesEmpty: "Nothing to note for this scene.",
    regenerateTitle: (scene: number) => `Regenerate the clip of scene ${scene}?`,
    regenerateBody: (cost: string) =>
      `A new clip version is made for ${cost}. The current one stays in the version history.`,
    regenerateConfirm: (cost: string) => `Regenerate · ${cost}`,
    approved: (approved: number, total: number) => `${approved} of ${total} approved`,
    stale: (count: number) => `${count} stale`,
    failed: (count: number) => `${count} failed`,
    running: (count: number) => `${count} running`,
    nothingRunning: "Nothing running",
    keysHint: "A approve · R regenerate · J/K scene · Space play · ? keys",
  },
  theme: {
    label: "Theme",
    dark: "Dark",
    light: "Light",
    system: "System",
  },
  density: {
    label: "Density",
    compact: "Compact",
    comfortable: "Comfortable",
  },
  locale: {
    label: "Language",
  },
} as const;

/** A catalogue's shape with the English texts widened: any string, the same parameters. */
type Widen<T> = T extends string
  ? string
  : T extends (...args: infer Args) => infer Result
    ? (...args: Args) => Widen<Result>
    : { readonly [Key in keyof T]: Widen<T[Key]> };

export type Messages = Widen<typeof en>;

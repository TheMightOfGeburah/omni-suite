---
name: omni-web-mobile
description: Engineer fast, accessible web and mobile applications using React, Next.js, TypeScript, Flutter, WCAG accessibility standards, and Core Web Vitals profiling.
category: engineering
license: MIT
---

# Omni Web & Mobile Engineering

Ship responsive, accessible, maintainable frontend and mobile applications with strong static typing, clean state boundaries, and verified browser/device behavior.

## Architecture & Type Safety

1. **Strict TypeScript / Dart Typing**: Keep `strict` compiler flags enabled, model API responses with validated schemas, and avoid unchecked `any` casts at component boundaries.
2. **State & Data Fetching**: Separate server cache state from local UI state; avoid redundant effects, waterfall fetches, and deeply nested prop drilling.
3. **Component Modularity**: Compose small, reusable primitives with explicit props and predictable keyboard/pointer interaction states.

## Accessibility & Core Web Vitals

- **Semantic HTML & ARIA**: Use native interactive elements (`button`, `a`, `input`, `label`), preserve visible focus indicators, and verify keyboard navigation order.
- **Performance Budgets**: Optimize Largest Contentful Paint (LCP), Interaction to Next Paint (INP), and Cumulative Layout Shift (CLS) with explicit media dimensions, code splitting, and memoized heavy lists.
- **Cross-Platform Mobile (Flutter / Responsive Web)**: Respect safe-area insets, dynamic font scaling, dark/light contrast ratios, and offline/slow-network error states.

## Verification Workflow

- Run typecheck, linter, and unit tests via `omni-run` before inspecting the rendered UI.
- Verify critical user journeys, console errors, and ARIA trees using Playwright (`@playwright/mcp`) or Chrome DevTools (`chrome-devtools-mcp`) against a local dev server.

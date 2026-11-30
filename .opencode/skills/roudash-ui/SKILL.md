---
name: roudash-ui
description: Apply the RouDash visual style to new or existing screens when asked for its warm charcoal and amber palette or its cream and ochre light theme.
---

# RouDash visual style

Build depth with a warm canvas, slightly lighter cards, and thin borders. Amber draws attention to actions. Category colors help users recognize the same resource across views.

1. **Start with the theme tokens.** Read the `tokens.css` file alongside this guide. In RouDash, use the existing variables: `handlers/assets/workspace.css` loads after `handlers/assets/base.css` and defines the current palette. In another project, copy both blocks from the standalone `tokens.css` into the theme stylesheet or map their values to equivalent variables.
2. **Choose colors by role.** Use `--bg-main` for the canvas, `--bg-sidebar` for navigation and toolbars, `--bg-card` for content surfaces, and `--bg-active` for selection. Use primary text for headings and values, secondary text for descriptions, and muted text for metadata. Pair an `--accent` background with `--on-accent` text on the primary action. Mark the active navigation item with the selection background, `--accent-light` text, and a 2 px accent line on the left.
3. **Keep category colors consistent.** RouDash uses amber for clusters, blue for ingresses, peach for hosts, lavender for namespaces, sage for services, and rose for plugins. In another domain, assign each category a color and carry it through badges, icons, and legends. For success, warning, and error states, use `--accent-green`, `--accent-orange`, and `--accent-red`, respectively. Pair each state with text or an icon.
4. **Set the type hierarchy.** Use `system-ui, sans-serif` for prose and controls, and `var(--mono)` for numbers, paths, breadcrumbs, and technical labels. Set page titles to `clamp(1.55rem,3vw,2.3rem)` with `1.15` line height and `-.055em` letter spacing. A short label above a title can use amber text at `.65rem` with `.14em` letter spacing. Give metric values more prominence than their captions by setting them at `1.65rem`.
5. **Choose the components the screen needs.**
   - **Cards:** Use a 1 px `--border` outline, a 12 px corner radius, and a `.75rem` gap between metric cards. Give metric cards a `linear-gradient(140deg,var(--card-sheen),var(--bg-card))` background. For a resource card, a 2 px stripe in its category color is enough.
   - **Controls:** Use 7 px corners, subtle borders, and `.2s` transitions. Strengthen the border on hover. For keyboard focus, use `outline: 2px solid var(--accent)` with a 2 px offset. Use unfilled `1.1em` icons with a `currentColor` stroke, a stroke width of `1.7`, and rounded caps.
   - **Layout:** For a workspace, use a 235 px sidebar, a toolbar at least 58 px tall, and a 380 px detail panel. At 1150 px and below, overlay the detail panel and switch from four metric cards per row to two. At 800 px and below, turn the navigation into a drawer with a dimmed backdrop.
   - **Texture:** Add a subtle radial glow in the dashboard’s top-right corner. Reserve the 18 px dot grid for the graph canvas or welcome screen. On the welcome screen, center a card up to 475 px wide with an 18 px corner radius.
6. **Check the result.** Review a screen in dark mode and with `data-theme="light"` on `<html>`. The cream and ochre light palette preserves the same color roles. If there is a theme switcher, restore the saved choice before first paint. Check keyboard focus and selection, readability on mobile, and that `prefers-reduced-motion` suppresses decorative motion.

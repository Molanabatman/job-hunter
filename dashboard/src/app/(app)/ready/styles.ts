// Class strings shared by the Ready to send page (server pieces) and its client
// pieces. Colours come from the design tokens in globals.css.

const BUTTON =
  "inline-flex min-h-11 items-center justify-center whitespace-nowrap rounded-lg px-4 text-sm font-medium disabled:opacity-60";

export const BUTTON_PRIMARY = `${BUTTON} bg-accent text-accent-ink hover:opacity-90`;
export const BUTTON_SECONDARY = `${BUTTON} border border-line bg-card text-ink hover:bg-line/60`;

/** Text fields. 16 px on a phone so iOS does not zoom in when one is focused. */
export const INPUT =
  "w-full rounded-lg border border-line bg-card px-3 py-2 text-base text-ink outline-none focus:border-accent sm:text-sm";

/** The small caps label above a pane or a section. */
export const SECTION_LABEL = "text-xs font-semibold uppercase tracking-wide text-muted";

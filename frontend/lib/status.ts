/** Same codes as the database. `next` says who acts next. */
export const STATUS = {
  submitted: { label: "To review", next: "staff" },
  info: { label: "Waiting for info", next: "organizer" },
  offered: { label: "Offer sent", next: "organizer" },
  in_discussion: { label: "In discussion", next: "staff" },
  expired: { label: "Offer ended", next: "staff" },
  approved: { label: "Approved", next: "done" },
  declined: { label: "Declined", next: "done" },
  closed: { label: "Closed", next: "done" },
} as const;

export type Status = keyof typeof STATUS;

const OPEN: readonly Status[] = ["submitted", "info", "offered", "in_discussion"];

/** Requests that are still open first. Inside each group the order stays the same. */
export const openFirst = <T extends { status: Status }>(requests: T[]): T[] => [
  ...requests.filter((r) => OPEN.includes(r.status)),
  ...requests.filter((r) => !OPEN.includes(r.status)),
];

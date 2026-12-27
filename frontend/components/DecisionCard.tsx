/** Where staff decide. Show only the buttons this status allows. There is never a box to edit Approve. */
export function DecisionCard({
  title = "Your decision",
  children,
}: {
  title?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="grid min-w-0 gap-2.5 rounded-lg border bg-card p-4 shadow-decision [&>button]:h-auto [&>button]:min-h-12 [&>button]:w-full [&>button]:py-2.5 [&>button]:whitespace-normal [&>button]:text-center sm:[&>button]:min-h-11">
      <h2 className="font-bold">{title}</h2>
      {children}
    </section>
  );
}

/** What the organizer wrote or countered, above the buttons. */
export function OrganizerSaid({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-md bg-info-soft px-3.5 py-3 text-info">
      <span className="text-xs">{label}</span>
      <p className="text-[15px] font-bold wrap-break-word">{children}</p>
    </div>
  );
}

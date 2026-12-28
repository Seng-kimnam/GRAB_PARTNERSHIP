type Found = { found: boolean; links: { title: string; url: string }[] };
export type OnlineCheckData = { event: Found; organization: Found | null; checked_at: string };

/** Text from a web page is only data: plain text, and only http and https links. */
function Result({ label, result }: { label: string; result: Found }) {
  const links = result.links.filter((link) => /^https?:\/\//i.test(link.url));
  return (
    <div className="grid gap-1">
      <h3 className="text-sm text-muted-foreground">{label}</h3>
      {result.found && links.length > 0 ? (
        <ul className="grid gap-1">
          {links.map((link) => (
            <li key={link.url}>
              <a href={link.url} target="_blank" rel="noopener noreferrer" className="break-words text-info hover:underline focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50">{link.title || link.url}</a>
            </li>
          ))}
        </ul>
      ) : (
        <p>We couldn’t find this online. This doesn’t mean it’s fake.</p>
      )}
    </div>
  );
}

/** Only information for staff. It hides nothing and never changes the score. */
export function OnlineCheck({ check }: { check: OnlineCheckData | null }) {
  return (
    <section className="grid gap-2">
      <h2 className="font-bold">Online check</h2>
      {!check && <p className="text-muted-foreground">No online check right now.</p>}
      {check && <Result label="Event" result={check.event} />}
      {check?.organization && <Result label="Organization" result={check.organization} />}
    </section>
  );
}

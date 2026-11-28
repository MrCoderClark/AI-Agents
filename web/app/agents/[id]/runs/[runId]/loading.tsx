export default function Loading() {
  return (
    <main className="flex h-dvh flex-col overflow-hidden" aria-busy="true">
      <p className="sr-only">Loading run</p>
      <div className="h-24 border-b border-border bg-surface" />
      <div className="flex min-h-0 flex-1">
        <div className="w-80 shrink-0 border-r border-border bg-surface" />
        <div className="min-w-0 flex-1 bg-canvas" />
      </div>
    </main>
  );
}

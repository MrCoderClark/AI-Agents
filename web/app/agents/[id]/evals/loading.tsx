export default function Loading() {
  return (
    <main className="flex h-dvh overflow-hidden" aria-busy="true">
      <p className="sr-only">Loading evals</p>
      <div className="w-14 shrink-0 border-r border-border bg-surface" />
      <div className="min-w-0 flex-1 bg-canvas" />
    </main>
  );
}

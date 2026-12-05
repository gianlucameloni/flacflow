export function Placeholder({ title, phase }: { title: string; phase: string }) {
  return (
    <div className="card mx-auto max-w-xl p-8 text-center">
      <h1 className="text-xl font-semibold">{title}</h1>
      <p className="mt-2 text-sm text-zinc-500">In arrivo nella {phase}.</p>
    </div>
  );
}

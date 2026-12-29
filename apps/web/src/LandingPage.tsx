const features = [
  {
    number: "01",
    title: "Your policies, in one place",
    description: "Add PDF, Markdown, and text documents to a knowledge base for your store.",
  },
  {
    number: "02",
    title: "Answers with sources",
    description: "Customer chat retrieves relevant policy details and shows where an answer came from.",
  },
  {
    number: "03",
    title: "A workspace for your team",
    description: "Manage documents and try customer chat from a dedicated merchant dashboard.",
  },
];

export default function LandingPage() {
  return (
    <div className="min-h-dvh bg-[#f7faf8] text-slate-950">
      <header className="border-b border-teal-950/10 bg-white/80">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-5 py-4 sm:px-8 lg:px-10">
          <a href="/" className="flex items-center gap-3" aria-label="SupportFlow home">
            <span className="flex size-10 items-center justify-center rounded-xl bg-teal-800 text-lg font-bold text-white">S</span>
            <span className="text-lg font-semibold tracking-tight">SupportFlow</span>
          </a>
          <nav className="hidden items-center gap-7 text-sm font-medium text-slate-600 md:flex" aria-label="Main navigation">
            <a href="#features" className="hover:text-teal-800">Features</a>
            <a href="#how-it-works" className="hover:text-teal-800">How it works</a>
          </nav>
          <div className="flex items-center gap-2 sm:gap-3">
            <a href="/login" className="rounded-lg px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-100">Sign in</a>
            <a href="/login?mode=register" className="rounded-xl bg-teal-800 px-4 py-2.5 text-sm font-semibold text-white hover:bg-teal-900">Get started</a>
          </div>
        </div>
      </header>

      <main>
        <section className="relative overflow-hidden px-5 pb-20 pt-16 sm:px-8 sm:pt-24 lg:px-10">
          <div className="pointer-events-none absolute -right-40 -top-36 size-[34rem] rounded-full bg-teal-100/70 blur-3xl" aria-hidden="true" />
          <div className="pointer-events-none absolute -bottom-48 -left-40 size-[30rem] rounded-full bg-emerald-100/60 blur-3xl" aria-hidden="true" />
          <div className="relative mx-auto grid max-w-7xl items-center gap-12 lg:grid-cols-[1.05fr_0.95fr] lg:gap-16">
            <div>
              <p className="inline-flex rounded-full border border-teal-200 bg-white px-4 py-2 text-xs font-bold uppercase tracking-[0.17em] text-teal-800">Customer support, made clearer</p>
              <h1 className="mt-6 max-w-2xl text-5xl font-semibold leading-[1.06] tracking-[-0.055em] sm:text-6xl">Helpful answers from the knowledge you trust.</h1>
              <p className="mt-6 max-w-xl text-lg leading-8 text-slate-600">Give customers a place to ask questions. SupportFlow uses your store documents to answer policy questions with citations and says when it cannot verify an answer.</p>
              <div className="mt-8 flex flex-wrap items-center gap-4">
                <a href="/login?mode=register" className="rounded-xl bg-teal-800 px-6 py-3.5 text-sm font-semibold text-white shadow-lg shadow-teal-900/10 hover:bg-teal-900">Create a workspace <span aria-hidden="true">→</span></a>
                <a href="#how-it-works" className="rounded-xl border border-slate-300 bg-white px-6 py-3.5 text-sm font-semibold text-slate-800 hover:border-teal-700">See how it works</a>
              </div>
              <p className="mt-5 text-xs text-slate-500">Start with your policies. No customer order connection is required.</p>
            </div>

            <div className="relative rounded-[2rem] border border-slate-200 bg-white p-4 shadow-[0_30px_100px_-45px_rgba(15,70,70,0.35)] sm:p-6" aria-label="Example customer chat preview">
              <div className="flex items-center justify-between border-b border-slate-100 pb-4">
                <div className="flex items-center gap-3"><span className="flex size-10 items-center justify-center rounded-xl bg-teal-800 font-bold text-white">S</span><div><p className="text-sm font-semibold">Store support</p><p className="text-xs text-slate-500">Answers from your documents</p></div></div>
                <span className="rounded-full bg-teal-50 px-2.5 py-1 text-[11px] font-semibold text-teal-800">Preview</span>
              </div>
              <div className="space-y-5 py-7">
                <div className="ml-auto max-w-[85%] rounded-2xl rounded-br-sm bg-slate-100 px-4 py-3 text-sm text-slate-700">What is the return window?</div>
                <div className="max-w-[90%] rounded-2xl rounded-bl-sm bg-teal-50 px-4 py-3 text-sm leading-6 text-slate-700">Your store policy says returns are accepted within the stated return period. <span className="font-semibold text-teal-800">[1]</span></div>
                <div className="max-w-[90%] rounded-xl border border-teal-100 bg-white px-4 py-3 text-xs text-slate-500"><span className="font-semibold text-teal-800">[1] Source</span> · Your returns policy</div>
              </div>
              <div className="flex items-center justify-between rounded-xl border border-slate-200 px-4 py-3 text-sm text-slate-400"><span>Ask a question…</span><span className="flex size-8 items-center justify-center rounded-lg bg-teal-800 text-white" aria-hidden="true">↑</span></div>
              <p className="mt-4 text-center text-[11px] text-slate-400">Illustrative example; answer content depends on uploaded documents.</p>
            </div>
          </div>
        </section>

        <section id="features" className="bg-white px-5 py-20 sm:px-8 lg:px-10">
          <div className="mx-auto max-w-7xl">
            <p className="text-xs font-bold uppercase tracking-[0.17em] text-teal-700">What you can do today</p>
            <h2 className="mt-3 max-w-xl text-3xl font-semibold tracking-tight sm:text-4xl">Give every answer a better starting point.</h2>
            <div className="mt-9 grid gap-4 md:grid-cols-3">
              {features.map((feature) => <article key={feature.number} className="rounded-2xl border border-slate-200 bg-[#f9fbfa] p-6"><span className="text-xs font-bold tracking-wider text-teal-700">{feature.number}</span><h3 className="mt-5 text-lg font-semibold">{feature.title}</h3><p className="mt-2 text-sm leading-6 text-slate-600">{feature.description}</p></article>)}
            </div>
          </div>
        </section>

        <section id="how-it-works" className="px-5 py-20 sm:px-8 lg:px-10">
          <div className="mx-auto grid max-w-7xl gap-10 lg:grid-cols-[0.8fr_1.2fr] lg:items-center">
            <div><p className="text-xs font-bold uppercase tracking-[0.17em] text-teal-700">How it works</p><h2 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">Set up in three simple steps.</h2><p className="mt-4 max-w-md text-sm leading-7 text-slate-600">You control the documents. Customers get answers with visible sources. Your team can test everything from the workspace.</p></div>
            <ol className="space-y-3">
              {["Create your merchant workspace", "Upload your store policies", "Open and share the customer chat page"].map((step, index) => <li key={step} className="flex items-center gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"><span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-teal-100 text-sm font-bold text-teal-800">{index + 1}</span><span className="text-sm font-semibold">{step}</span></li>)}
            </ol>
          </div>
        </section>

        <section className="px-5 pb-20 sm:px-8 lg:px-10"><div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-6 rounded-3xl bg-teal-950 px-7 py-9 text-white sm:px-10"><div><h2 className="text-2xl font-semibold tracking-tight">Ready to try SupportFlow?</h2><p className="mt-2 text-sm text-teal-100/80">Create a workspace and bring your first policy document.</p></div><a href="/login?mode=register" className="rounded-xl bg-white px-5 py-3 text-sm font-semibold text-teal-950 hover:bg-teal-50">Get started →</a></div></section>
      </main>

      <footer className="border-t border-slate-200 bg-white px-5 py-6 sm:px-8 lg:px-10"><div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 text-xs text-slate-500"><span>© {new Date().getFullYear()} SupportFlow</span><span>Support built on your store's knowledge.</span></div></footer>
    </div>
  );
}

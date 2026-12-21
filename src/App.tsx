import { FileText, FolderGit2 } from 'lucide-react';

export function App() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-stone-50 px-6 py-16 text-stone-900">
      <section className="w-full max-w-xl border border-stone-200 bg-white p-8 sm:p-10">
        <div className="flex items-center gap-3 text-stone-600">
          <FolderGit2 className="h-5 w-5 shrink-0" strokeWidth={1.75} />
          <span className="font-mono text-sm">Aviral-Saxenaa/new-assignment</span>
        </div>

        <h1 className="mt-5 text-3xl font-semibold tracking-tight text-stone-950">
          new-assignment
        </h1>

        <p className="mt-3 text-base leading-relaxed text-stone-600">
          This repository was imported with only a README file and no application
          source code. The workspace is now configured and ready to run—describe
          what you want to build, or re-import the branch containing your code.
        </p>

        <div className="mt-8 border-t border-stone-200 pt-5">
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-stone-500">
            <FileText className="h-4 w-4 shrink-0" strokeWidth={1.75} />
            <span>Imported file</span>
          </div>
          <pre className="mt-3 border border-stone-200 bg-stone-50 px-4 py-3 font-mono text-sm text-stone-800">
            # new-assignment
          </pre>
        </div>
      </section>
    </main>
  );
}

export default App;

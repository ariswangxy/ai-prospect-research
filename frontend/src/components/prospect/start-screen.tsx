"use client";

import { useRef, useState } from "react";
import { ArrowUp, Database, Link2, Loader2, Upload, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { parseCsv, parseUrls } from "@/lib/input";

export interface CompanyInput {
  kind: "sample" | "urls" | "csv";
  urls: string[];
  label: string;
}

export const EXAMPLES = [
  { label: "Estate planning software", text: "" }, // filled with the demo prompt from the backend
  {
    label: "Payroll for clinics",
    text: "I sell payroll software to healthcare practices. Find independent dental and medical clinics in the US with 10 to 100 employees.",
  },
  {
    label: "Compliance for SaaS",
    text: "I sell SOC 2 compliance automation. Find B2B SaaS companies that sell to enterprise customers and handle sensitive customer data.",
  },
];

interface Props {
  prompt: string;
  onPrompt: (value: string) => void;
  companies: CompanyInput | null;
  onCompanies: (value: CompanyInput | null) => void;
  demoPrompt: string;
  demoCount: number;
  maxCompanies: number;
  busy: boolean;
  error: string | null;
  onSubmit: () => void;
}

export function StartScreen(props: Props) {
  const { prompt, onPrompt, companies, onCompanies, demoPrompt, demoCount, maxCompanies, busy, error, onSubmit } = props;
  const [pasteOpen, setPasteOpen] = useState(false);
  const [pasted, setPasted] = useState("");
  const [inputError, setInputError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const examples = EXAMPLES.map((e, i) => (i === 0 ? { ...e, text: demoPrompt } : e));

  const accept = (urls: string[], kind: CompanyInput["kind"], label: string) => {
    if (!urls.length) return setInputError("No website addresses found.");
    if (urls.length > maxCompanies) return setInputError(`Up to ${maxCompanies} companies per run (found ${urls.length}).`);
    setInputError(null);
    onCompanies({ kind, urls, label });
  };

  const onFile = async (file: File | undefined) => {
    if (!file) return;
    accept(parseCsv(await file.text()), "csv", file.name);
    if (fileRef.current) fileRef.current.value = "";
  };

  const useSample = () => {
    onCompanies({ kind: "sample", urls: [], label: `${demoCount} sample companies · pre-researched` });
    if (!prompt.trim()) onPrompt(demoPrompt);
    setInputError(null);
  };

  const canSubmit = prompt.trim().length > 0 && !!companies && !busy;

  return (
    <main className="flex flex-1 flex-col items-center px-6 pb-16 pt-[14vh]">
      <div className="flex w-full max-w-[720px] flex-col gap-5">
        <div className="flex flex-col gap-2 text-center">
          <h1 className="text-[32px] font-semibold tracking-[-0.02em]">Who are you looking for?</h1>
          <p className="text-[15px] text-muted-foreground">
            Describe your ideal customer and add companies. The agent researches, qualifies and ranks them.
          </p>
        </div>

        <form
          className="rounded-[14px] border border-input bg-card p-3.5 pb-2.5 shadow-[0_1px_2px_rgba(31,30,27,0.04)] focus-within:border-ring"
          onSubmit={(e) => {
            e.preventDefault();
            if (canSubmit) onSubmit();
          }}
        >
          <label htmlFor="icp-prompt" className="sr-only">Describe your ideal customer</label>
          <Textarea
            id="icp-prompt"
            value={prompt}
            onChange={(e) => onPrompt(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                if (canSubmit) onSubmit();
              }
            }}
            rows={3}
            placeholder="I'm selling estate planning software. Find companies in my list that are independent financial advisory firms…"
            className="min-h-[76px] resize-none border-0 bg-transparent p-0.5 text-[15px] leading-relaxed shadow-none focus-visible:ring-0"
          />
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {companies ? (
              <span className="inline-flex h-7 items-center gap-1.5 rounded-md bg-[#eef2fd] pl-2.5 pr-1 text-[13px] text-[#2f4bb8]">
                {companies.kind === "sample" ? <Database className="size-3.5" /> : <Link2 className="size-3.5" />}
                {companies.kind === "sample" ? companies.label : `${companies.urls.length} companies · ${companies.label}`}
                <button
                  type="button"
                  aria-label="Remove companies"
                  onClick={() => onCompanies(null)}
                  className="rounded p-0.5 hover:bg-[#dfe6fb]"
                >
                  <X className="size-3.5" />
                </button>
              </span>
            ) : (
              <>
                <Button type="button" variant="outline" size="sm" onClick={() => setPasteOpen(true)} className="text-[#55534c]">
                  <Link2 /> Paste URLs
                </Button>
                <Button type="button" variant="outline" size="sm" onClick={() => fileRef.current?.click()} className="text-[#55534c]">
                  <Upload /> Upload CSV
                </Button>
                <input ref={fileRef} type="file" accept=".csv,text/csv" className="hidden" onChange={(e) => onFile(e.target.files?.[0])} />
                <Button type="button" variant="ghost" size="sm" onClick={useSample} className="text-link hover:text-link">
                  Try sample dataset
                </Button>
              </>
            )}
            <div className="flex-1" />
            <Button type="submit" size="icon" disabled={!canSubmit} aria-label="Generate criteria" className="size-[34px] rounded-full">
              {busy ? <Loader2 className="motion-safe:animate-spin" /> : <ArrowUp />}
            </Button>
          </div>
        </form>

        {(inputError || error) && <p className="text-center text-[13px] text-destructive">{inputError || error}</p>}

        <div className="flex flex-wrap justify-center gap-2">
          {examples.map((e) => (
            <button
              key={e.label}
              type="button"
              onClick={() => onPrompt(e.text)}
              className="h-[30px] rounded-full border border-border px-3 text-[13px] text-[#55534c] transition-colors hover:bg-card hover:text-foreground"
            >
              {e.label}
            </button>
          ))}
        </div>
      </div>

      <Dialog open={pasteOpen} onOpenChange={setPasteOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Paste company websites</DialogTitle>
            <DialogDescription>One per line, or separated by commas. Up to {maxCompanies}.</DialogDescription>
          </DialogHeader>
          <Textarea
            value={pasted}
            onChange={(e) => setPasted(e.target.value)}
            rows={7}
            placeholder={"acmewealth.com\nhttps://www.examplefinancial.com"}
            className="min-h-[150px] font-mono text-[13px]"
            aria-label="Company websites"
          />
          <DialogFooter>
            <span className="mr-auto self-center text-xs text-muted-foreground">{parseUrls(pasted).length} websites found</span>
            <Button
              onClick={() => {
                accept(parseUrls(pasted), "urls", "pasted");
                setPasteOpen(false);
              }}
              disabled={!parseUrls(pasted).length}
            >
              Add companies
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </main>
  );
}

"use client";

import { FileText } from "lucide-react";

import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import type { Citation } from "@/lib/api";

export function CitationList({ citations }: { citations: Citation[] }) {
  if (citations.length === 0) {
    return null;
  }
  return (
    <div className="space-y-2">
      <h3 className="flex items-center gap-2 text-sm font-medium">
        <FileText className="size-4 text-primary" />
        Citations
      </h3>
      <Accordion type="multiple" className="w-full">
        {citations.map((citation, index) => (
          <AccordionItem
            key={`${citation.chunk_id}-${index}`}
            value={`${citation.chunk_id}-${index}`}
          >
            <AccordionTrigger className="text-left">
              <span className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-primary">
                  {citation.marker}
                </span>
                <span>{citation.subject ?? "(no subject)"}</span>
                {citation.sender ? (
                  <span className="text-xs text-muted-foreground">
                    {citation.sender}
                  </span>
                ) : null}
                {citation.sent_at ? (
                  <span className="text-xs text-muted-foreground">
                    {citation.sent_at.slice(0, 10)}
                  </span>
                ) : null}
              </span>
            </AccordionTrigger>
            <AccordionContent className="space-y-2">
              {citation.quoted_text ? (
                <blockquote className="border-l-2 border-primary/50 pl-3 text-sm whitespace-pre-wrap text-muted-foreground">
                  {citation.quoted_text}
                </blockquote>
              ) : null}
              <p className="font-mono text-xs text-muted-foreground">
                resource: {citation.resource_id}
              </p>
            </AccordionContent>
          </AccordionItem>
        ))}
      </Accordion>
    </div>
  );
}

"use client";

import { FormEvent, useState } from "react";
import { Loader2, MessageSquareText, Send } from "lucide-react";
import type Keycloak from "keycloak-js";

import { CitationList } from "@/components/citation-list";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import {
  ApiError,
  SessionExpiredError,
  apiFetch,
  type AnswerResponse,
  type RagMode,
} from "@/lib/api";

interface Exchange {
  id: string;
  query: string;
  response: AnswerResponse;
}

export function RagChat({
  keycloak,
  onSessionExpired,
}: {
  keycloak: Keycloak;
  onSessionExpired: () => void;
}) {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<RagMode>("hybrid");
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exchanges, setExchanges] = useState<Exchange[]>([]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const trimmed = query.trim();
    if (!trimmed) {
      return;
    }
    setAsking(true);
    setError(null);
    try {
      const response = await apiFetch<AnswerResponse>(
        keycloak,
        "/api/rag/v1/answer",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ query: trimmed, mode, limit: 10 }),
        },
      );
      setExchanges((current) => [
        { id: response.request_id, query: trimmed, response },
        ...current,
      ]);
      setQuery("");
    } catch (caught) {
      if (caught instanceof SessionExpiredError) {
        onSessionExpired();
        return;
      }
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Could not get an answer from Rosalind.",
      );
    } finally {
      setAsking(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-lg">
          <MessageSquareText className="size-4 text-primary" />
          Ask Rosalind
        </CardTitle>
        <CardDescription>
          Answers are grounded only in your indexed email data and include
          citations.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <form onSubmit={submit} className="space-y-3">
          <Textarea
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Ask a question about your email…"
            rows={3}
            maxLength={2000}
            disabled={asking}
          />
          <div className="flex flex-wrap items-center justify-between gap-3">
            <Tabs
              value={mode}
              onValueChange={(value) => setMode(value as RagMode)}
            >
              <TabsList>
                <TabsTrigger value="hybrid">Hybrid</TabsTrigger>
                <TabsTrigger value="lexical">Lexical</TabsTrigger>
                <TabsTrigger value="semantic">Semantic</TabsTrigger>
              </TabsList>
            </Tabs>
            <Button type="submit" disabled={asking || !query.trim()}>
              {asking ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Send className="size-4" />
              )}
              Ask
            </Button>
          </div>
        </form>
        {error ? (
          <Alert variant="destructive">
            <AlertTitle>Question failed</AlertTitle>
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        ) : null}
        {exchanges.map((exchange) => (
          <div
            key={exchange.id}
            className="space-y-3 rounded-lg border border-border bg-muted/20 p-4"
          >
            <p className="text-sm font-medium">{exchange.query}</p>
            {exchange.response.insufficient_evidence ? (
              <Alert>
                <AlertTitle>Not enough evidence</AlertTitle>
                <AlertDescription>{exchange.response.answer}</AlertDescription>
              </Alert>
            ) : (
              <div className="text-sm leading-relaxed whitespace-pre-wrap">
                {exchange.response.answer}
              </div>
            )}
            <CitationList citations={exchange.response.citations} />
            {exchange.response.warnings.length > 0 ? (
              <p className="text-xs text-muted-foreground">
                Warnings: {exchange.response.warnings.join(", ")}
              </p>
            ) : null}
            {exchange.response.model ? (
              <p className="text-xs text-muted-foreground">
                Model: {exchange.response.model}
              </p>
            ) : null}
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

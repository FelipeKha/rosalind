"use client";

import { Mail, Sparkles } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import type { RosalindAuth } from "@/lib/use-rosalind-auth";

export function SignedOut({ auth }: { auth: RosalindAuth }) {
  return (
    <Card className="overflow-hidden">
      <CardHeader className="gap-2">
        <div className="flex size-10 items-center justify-center rounded-full bg-primary text-primary-foreground">
          <Sparkles className="size-5" />
        </div>
        <CardTitle className="text-2xl">Your private data space</CardTitle>
        <CardDescription>
          Sign in to manage your Rosalind mailbox and ask questions about your
          email data.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-wrap gap-3">
        <Button onClick={() => void auth.signIn()}>
          <Mail className="size-4" />
          Sign in
        </Button>
        <Button variant="outline" onClick={() => void auth.signUp()}>
          Create account
        </Button>
      </CardContent>
    </Card>
  );
}

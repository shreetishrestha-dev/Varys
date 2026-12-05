"use client";

import { useState } from "react";
import { Loader2, RefreshCw } from "lucide-react";
import { Button } from "./ui/button";
import { processNewCompany, RERUN_SCRAPE_LIMIT } from "../api/appApi";

// Re-scrapes Reddit for an existing company. The backend takes the diff against the DB, so
// only mentions that aren't stored yet go through the LLM steps. `onStarted` is called when a
// run starts, or when one is already running (409), so the caller can open the monitor.
export default function RescrapeButton({ company, limit = RERUN_SCRAPE_LIMIT, onStarted }) {
  const [isStarting, setIsStarting] = useState(false);
  const [error, setError] = useState("");

  const handleClick = async () => {
    setIsStarting(true);
    setError("");
    try {
      await processNewCompany(company, { limit, allSteps: true });
      onStarted?.(company);
    } catch (err) {
      if (err.status === 409) {
        onStarted?.(company);
      } else {
        setError(err.message || "Failed to start");
      }
    } finally {
      setIsStarting(false);
    }
  };

  return (
    <div className="flex flex-col items-end">
      <Button
        type="button"
        variant="outline"
        onClick={handleClick}
        disabled={isStarting || !company}
        title={`Scrape Reddit again for ${company} and add only mentions that aren't stored yet`}
      >
        {isStarting ? (
          <Loader2 className="mr-2 h-4 w-4 animate-spin" />
        ) : (
          <RefreshCw className="mr-2 h-4 w-4" />
        )}
        Check for new mentions
      </Button>
      {error && <span className="mt-1 text-xs text-red-600">{error}</span>}
    </div>
  );
}

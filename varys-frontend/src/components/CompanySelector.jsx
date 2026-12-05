"use client"
import { useEffect, useRef, useState } from "react"
import { Button } from "./ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select"
import { fetchCompanies } from "../api/appApi"

export default function CompanySelector({ selectedCompany, onCompanyChange }) {
  const [result, setResult] = useState({ status: "loading", companies: [] })
  const [attempt, setAttempt] = useState(0)
  const retryRef = useRef(null)
  const triggerRef = useRef(null)
  const messageRef = useRef(null)
  const restoreFocus = useRef(false)

  useEffect(() => {
    const controller = new AbortController()

    fetchCompanies({ signal: controller.signal, throwOnError: true })
      .then((companies) => {
        if (controller.signal.aborted) return
        restoreFocus.current =
          retryRef.current !== null && document.activeElement === retryRef.current
        setResult({ status: companies.length ? "ready" : "empty", companies })
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setResult({ status: "error", companies: [] })
        }
      })

    return () => controller.abort()
  }, [attempt])

  useEffect(() => {
    if (!restoreFocus.current) return
    restoreFocus.current = false
    const target = result.status === "ready" ? triggerRef.current : messageRef.current
    target?.focus()
  }, [result.status])

  const retrying = result.status === "retrying"
  const showRetry = result.status === "error" || retrying
  const message = {
    loading: "Loading companies...",
    retrying: "Retrying...",
    error: "Couldn’t load companies.",
    empty: "No companies yet.",
    ready: "",
  }[result.status]

  function retry() {
    if (retrying) return
    setResult({ status: "retrying", companies: [] })
    setAttempt((previous) => previous + 1)
  }

  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2">
      <span
        ref={messageRef}
        role="status"
        tabIndex={result.status === "empty" ? -1 : undefined}
        className={result.status === "ready" ? "sr-only" : "text-sm"}
      >
        {message}
      </span>
      {showRetry && (
        <Button
          ref={retryRef}
          type="button"
          variant="outline"
          size="sm"
          aria-disabled={retrying}
          onClick={retry}
        >
          Retry
        </Button>
      )}
      {result.status === "ready" && (
        <Select value={selectedCompany} onValueChange={onCompanyChange}>
          <SelectTrigger ref={triggerRef} aria-label="Company to analyze" className="w-[280px] max-w-full bg-white z-50">
            <SelectValue placeholder="Choose company to analyze" />
          </SelectTrigger>
          <SelectContent className="bg-white z-50 border border-border shadow-lg animate-in fade-in opacity-100">
            {result.companies.map((company) => (
              <SelectItem key={company.id} value={company.name} className="text-black">
                {company.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
    </div>
  )
}

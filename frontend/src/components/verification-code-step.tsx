"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { ChevronLeft, Loader2, Send } from "lucide-react";

import { authService, BazmlyApiError, VerificationPurpose } from "@/lib/api";
import { formatPhone } from "@/lib/phone";

const CODE_LENGTH = 6;

type Props = {
  isDark: boolean;
  /** E.164, `+998901234567`. */
  phone: string;
  purpose: VerificationPurpose;
  onVerified: (verificationToken: string) => void;
  onBack: () => void;
};

/**
 * "Telegram'ga kod yuborildi": sends a code to the number's Telegram on arrival,
 * takes the six digits and trades them for a verification token.
 *
 * The code goes out once per visit — React's development double effect would
 * otherwise send two and trip the one-minute cooldown on the second.
 */
export function VerificationCodeStep({ isDark, phone, purpose, onVerified, onBack }: Props) {
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [noTelegram, setNoTelegram] = useState(false);
  const [sending, setSending] = useState(false);
  const [checking, setChecking] = useState(false);
  const [resendIn, setResendIn] = useState(0);
  const sentOnce = useRef(false);

  const send = useCallback(async () => {
    setSending(true);
    setError("");
    try {
      const sent = await authService.sendPhoneCode(phone, purpose);
      setResendIn(sent.resend_after_seconds);
    } catch (err) {
      if (err instanceof BazmlyApiError && err.code === "phone_has_no_telegram") setNoTelegram(true);
      const retry = err instanceof BazmlyApiError ? Number(err.details?.retry_after_seconds) : 0;
      if (retry > 0) setResendIn(retry);
      setError(err instanceof Error ? err.message : "Kodni yuborib bo'lmadi");
    } finally {
      setSending(false);
    }
  }, [phone, purpose]);

  useEffect(() => {
    if (sentOnce.current) return;
    sentOnce.current = true;
    send();
  }, [send]);

  useEffect(() => {
    if (resendIn <= 0) return;
    const timer = setTimeout(() => setResendIn((s) => s - 1), 1000);
    return () => clearTimeout(timer);
  }, [resendIn]);

  const verify = async (value: string) => {
    if (value.length !== CODE_LENGTH || checking) return;
    setChecking(true);
    setError("");
    try {
      onVerified(await authService.verifyPhoneCode(phone, purpose, value));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Kod noto'g'ri");
      setCode("");
    } finally {
      setChecking(false);
    }
  };

  const minutes = `${Math.floor(resendIn / 60)}:${String(resendIn % 60).padStart(2, "0")}`;

  return (
    <div className="space-y-4 flex-1 flex flex-col justify-between animate-scale-up">
      <div className="space-y-5">
        <div className="space-y-1.5 text-left">
          <div className="flex items-center gap-1.5 -ml-2">
            <button type="button" onClick={onBack} className="p-1 rounded-lg cursor-pointer text-zinc-950 dark:text-white hover:opacity-75">
              <ChevronLeft className="h-7 w-7 stroke-[2.5px]" />
            </button>
            <h2 className={`text-2xl font-extrabold ${isDark ? "text-white" : "text-black"}`}>Tasdiqlash kodi</h2>
          </div>
          <p className={`text-xs ${isDark ? "text-white/60" : "text-zinc-500"} pl-7`}>
            Kod <span className="font-bold">{formatPhone(phone)}</span> raqamining Telegramiga yuborildi.
          </p>
        </div>

        <div className={`flex items-center gap-3 p-3 rounded-2xl ${isDark ? "bg-[#2AABEE]/10" : "bg-[#2AABEE]/10"}`}>
          <span className="w-9 h-9 rounded-full bg-[#2AABEE] text-white flex items-center justify-center shrink-0">
            <Send className="w-4 h-4 -ml-0.5" />
          </span>
          <p className={`text-xs leading-relaxed ${isDark ? "text-white/80" : "text-zinc-700"}`}>
            Telegram&apos;da <span className="font-bold">«Verification Codes»</span> dan kelgan 6 xonali kodni kiriting.
          </p>
        </div>

        {error && (
          <div className="rounded-xl bg-red-500/10 border border-red-500/20 p-3 text-xs text-red-400 text-center font-bold">{error}</div>
        )}

        {!noTelegram && (
          <input
            autoFocus
            inputMode="numeric"
            autoComplete="one-time-code"
            value={code}
            onChange={(e) => {
              const value = e.target.value.replace(/\D/g, "").slice(0, CODE_LENGTH);
              setCode(value);
              if (value.length === CODE_LENGTH) verify(value);
            }}
            placeholder="••••••"
            aria-label="Tasdiqlash kodi"
            className={`w-full py-4 rounded-2xl border text-center text-3xl font-black tracking-[0.5em] outline-none focus:border-[#FF5A00] ${
              isDark ? "bg-[#2C2C2E]/60 border-white/10 text-white" : "bg-white border-zinc-200 text-black"
            }`}
          />
        )}

        <div className="text-center">
          {sending ? (
            <Loader2 className="h-4 w-4 animate-spin inline text-[#FF5A00]" />
          ) : noTelegram ? (
            <button type="button" onClick={onBack} className="text-sm font-bold text-[#FF5A00] cursor-pointer">
              Boshqa raqam kiritish
            </button>
          ) : resendIn > 0 ? (
            <span className={`text-xs ${isDark ? "text-white/50" : "text-zinc-400"}`}>Kodni qayta yuborish: {minutes}</span>
          ) : (
            <button type="button" onClick={send} className="text-sm font-bold text-[#FF5A00] cursor-pointer">
              Kodni qayta yuborish
            </button>
          )}
        </div>
      </div>

      {!noTelegram && (
        <button
          type="button"
          disabled={code.length !== CODE_LENGTH || checking}
          onClick={() => verify(code)}
          className={`w-full py-4 rounded-full font-bold text-sm tracking-wide transition-all shadow-lg flex items-center justify-center gap-2 ${
            code.length === CODE_LENGTH
              ? "bg-[#FF5A00] text-white shadow-[#FF5A00]/25 cursor-pointer"
              : isDark
                ? "bg-white/10 text-white/30 cursor-not-allowed"
                : "bg-[#FF5A00]/20 text-[#FF5A00]/45 cursor-not-allowed"
          }`}
        >
          {checking && <Loader2 className="h-4 w-4 animate-spin" />}
          Tasdiqlash
        </button>
      )}
    </div>
  );
}

"use strict";

function isFrontendUrl(url, origin) {
  try {
    const parsed = new URL(url);
    return parsed.origin === origin;
  } catch {
    return false;
  }
}

function isApprovedIpcSender(event, frontendOrigin, startupUrl, expectedWebContents) {
  const frame = event.senderFrame;
  if (!frame || frame !== event.sender?.mainFrame || event.sender !== expectedWebContents) return false;
  return frame.url === startupUrl || isFrontendUrl(frame.url, frontendOrigin);
}

function isAllowedExternalUrl(url) {
  try {
    return ["http:", "https:"].includes(new URL(url).protocol);
  } catch {
    return false;
  }
}

module.exports = { isFrontendUrl, isApprovedIpcSender, isAllowedExternalUrl };

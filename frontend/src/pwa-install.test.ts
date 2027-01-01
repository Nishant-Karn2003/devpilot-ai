import { afterEach, describe, expect, it, vi } from 'vitest';
import { getInstallInstructions, hasInstallPrompt, promptInstall, subscribeToInstallPrompt } from './pwa-install';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('PWA installation', () => {
  it('captures the browser prompt before the install page is opened', async () => {
    const prompt = vi.fn().mockResolvedValue(undefined);
    const listener = vi.fn();
    const unsubscribe = subscribeToInstallPrompt(listener);
    const event = new Event('beforeinstallprompt', { cancelable: true });
    Object.defineProperties(event, {
      prompt: { value: prompt },
      userChoice: { value: Promise.resolve({ outcome: 'accepted', platform: 'web' }) },
    });

    window.dispatchEvent(event);

    expect(event.defaultPrevented).toBe(true);
    expect(hasInstallPrompt()).toBe(true);
    expect(listener).toHaveBeenLastCalledWith(true);
    await expect(promptInstall()).resolves.toBe('accepted');
    expect(prompt).toHaveBeenCalledOnce();
    expect(hasInstallPrompt()).toBe(false);
    expect(listener).toHaveBeenLastCalledWith(false);
    unsubscribe();
  });

  it('provides platform-specific steps when no prompt is available', () => {
    expect(getInstallInstructions('Android')).toContain('Android');
    expect(getInstallInstructions('iPhone')).toContain('Safari');
  });
});

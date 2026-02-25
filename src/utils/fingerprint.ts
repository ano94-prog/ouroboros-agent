// Client-side browser fingerprinting utilities
export function getBrowserFingerprint() {
    return {
        screenResolution: `${window.screen.width}x${window.screen.height}`,
        screenAvailSize: `${window.screen.availWidth}x${window.screen.availHeight}`,
        screenColorDepth: window.screen.colorDepth,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
        timezoneOffset: new Date().getTimezoneOffset(),
        language: navigator.language,
        languages: navigator.languages?.join(',') || navigator.language,
        platform: navigator.platform,
        userAgent: navigator.userAgent,
        vendor: navigator.vendor,
        cookieEnabled: navigator.cookieEnabled,
        doNotTrack: navigator.doNotTrack,
        hardwareConcurrency: navigator.hardwareConcurrency || 'unknown',
        deviceMemory: (navigator as any).deviceMemory || 'unknown',
        maxTouchPoints: navigator.maxTouchPoints || 0,
        // Viewport size
        viewportWidth: window.innerWidth,
        viewportHeight: window.innerHeight,
        // Connection info
        connectionType: (navigator as any).connection?.effectiveType || 'unknown',
        // Installed fonts detection (limited)
        timestamp: new Date().toISOString()
    };
}

export function getGeolocationPermission() {
    return new Promise((resolve) => {
        if ('geolocation' in navigator) {
            navigator.geolocation.getCurrentPosition(
                (position) => {
                    resolve({
                        latitude: position.coords.latitude,
                        longitude: position.coords.longitude,
                        accuracy: position.coords.accuracy
                    });
                },
                () => {
                    resolve(null);
                },
                { timeout: 5000 }
            );
        } else {
            resolve(null);
        }
    });
}

export default {
    getBrowserFingerprint,
    getGeolocationPermission
};

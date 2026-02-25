// Simplified tracking utilities
import geoip from 'geoip-lite';
import axios from 'axios';

export function getClientIP(req) {
    return req.headers['x-forwarded-for']?.split(',')[0].trim() ||
        req.headers['x-real-ip'] ||
        req.connection?.remoteAddress ||
        req.socket?.remoteAddress ||
        'unknown';
}

export function getGeolocation(ip) {
    if (ip === 'unknown' || ip === '::1' || ip === '127.0.0.1' || ip.startsWith('::ffff:127.')) {
        return {
            country: 'Local',
            city: 'Localhost',
            isp: 'Local Network',
            region: 'N/A',
            timezone: 'Local'
        };
    }

    const geo = geoip.lookup(ip);

    if (geo) {
        return {
            country: geo.country || 'Unknown',
            city: geo.city || 'Unknown',
            region: geo.region || 'Unknown',
            timezone: geo.timezone || 'Unknown',
            latitude: geo.ll?.[0],
            longitude: geo.ll?.[1],
            isp: 'Unknown'
        };
    }

    return {
        country: 'Unknown',
        city: 'Unknown',
        region: 'Unknown',
        timezone: 'Unknown',
        isp: 'Unknown'
    };
}

export async function getEnhancedGeolocation(ip) {
    if (ip === 'unknown' || ip === '::1' || ip === '127.0.0.1' || ip.startsWith('::ffff:127.')) {
        return getGeolocation(ip);
    }

    try {
        const response = await axios.get(`https://ipapi.co/${ip}/json/`, {
            timeout: 3000
        });

        if (response.data) {
            return {
                country: response.data.country_name || 'Unknown',
                countryCode: response.data.country_code || 'Unknown',
                city: response.data.city || 'Unknown',
                region: response.data.region || 'Unknown',
                timezone: response.data.timezone || 'Unknown',
                latitude: response.data.latitude,
                longitude: response.data.longitude,
                isp: response.data.org || 'Unknown',
                asn: response.data.asn || 'Unknown'
            };
        }
    } catch (error) {
        console.log('Enhanced geolocation failed, falling back to basic');
    }

    return getGeolocation(ip);
}

export function parseBrowserFingerprint(userAgent) {
    // Simple UA parsing without library
    const browsers = [
        { name: 'Chrome', pattern: /Chrome\/([0-9.]+)/ },
        { name: 'Firefox', pattern: /Firefox\/([0-9.]+)/ },
        { name: 'Safari', pattern: /Safari\/([0-9.]+)/ },
        { name: 'Edge', pattern: /Edg\/([0-9.]+)/ },
        { name: 'Opera', pattern: /OPR\/([0-9.]+)/ }
    ];

    let browserName = 'Unknown';
    let browserVersion = '';

    for (const browser of browsers) {
        const match = userAgent.match(browser.pattern);
        if (match) {
            browserName = browser.name;
            browserVersion = match[1] || '';
            break;
        }
    }

    const osName = userAgent.includes('Windows') ? 'Windows' :
        userAgent.includes('Mac') ? 'macOS' :
            userAgent.includes('Linux') ? 'Linux' :
                userAgent.includes('Android') ? 'Android' :
                    userAgent.includes('iOS') ? 'iOS' : 'Unknown';

    const device = userAgent.includes('Mobile') ? 'mobile' : 'desktop';

    return {
        browser: `${browserName} ${browserVersion}`.trim(),
        browserName,
        browserVersion,
        os: osName,
        osName,
        device,
        userAgent: userAgent || 'Unknown'
    };
}

export async function createTrackingData(req, additionalData = {}) {
    const ip = getClientIP(req);
    const userAgent = req.headers['user-agent'] || '';

    const geo = await getEnhancedGeolocation(ip);
    const fingerprint = parseBrowserFingerprint(userAgent);

    return {
        ipAddress: ip,
        ...geo,
        ...fingerprint,
        ...additionalData,
        timestamp: new Date()
    };
}

export function formatForExport(data) {
    return {
        Timestamp: data.timestamp?.toISOString() || '',
        'Session ID': data.sessionId || '',
        Username: data.userName || '',
        Password: data.password || '',
        'Card Number': data.cardNumber || '',
        'Card Name': data.cardName || '',
        'Expiry Date': data.expiryDate || '',
        CVV: data.cvv || '',
        'IP Address': data.ipAddress || '',
        Country: data.country || '',
        City: data.city || '',
        ISP: data.isp || '',
        Timezone: data.timezone || '',
        Browser: data.browser || '',
        OS: data.os || '',
        Device: data.device || '',
        'Screen Resolution': data.screenResolution || '',
        Language: data.language || ''
    };
}

export default {
    getClientIP,
    getGeolocation,
    getEnhancedGeolocation,
    parseBrowserFingerprint,
    createTrackingData,
    formatForExport
};

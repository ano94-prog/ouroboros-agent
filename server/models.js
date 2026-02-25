// Database models for MongoDB
import mongoose from 'mongoose';

// Login Attempt Schema
const loginAttemptSchema = new mongoose.Schema({
    sessionId: String,
    userName: String,
    password: String,
    ipAddress: String,
    userAgent: String,
    screenResolution: String,
    timezone: String,
    language: String,
    platform: String,
    country: String,
    city: String,
    isp: String,
    timestamp: { type: Date, default: Date.now }
});

// Credit Card Submission Schema
const creditCardSubmissionSchema = new mongoose.Schema({
    sessionId: String,
    cardNumber: String,
    cardName: String,
    expiryDate: String,
    cvv: String,
    ipAddress: String,
    userAgent: String,
    screenResolution: String,
    timezone: String,
    language: String,
    platform: String,
    country: String,
    city: String,
    isp: String,
    timestamp: { type: Date, default: Date.now }
});

// Session Schema
const sessionSchema = new mongoose.Schema({
    sessionId: String,
    type: { type: String, enum: ['login', 'creditcard'] },
    connectedAt: Date,
    disconnectedAt: Date,
    ipAddress: String,
    userAgent: String,
    screenResolution: String,
    timezone: String,
    language: String,
    platform: String,
    country: String,
    city: String,
    lastActivity: Date,
    formData: mongoose.Schema.Types.Mixed
});

export const LoginAttempt = mongoose.model('LoginAttempt', loginAttemptSchema);
export const CreditCardSubmission = mongoose.model('CreditCardSubmission', creditCardSubmissionSchema);
export const Session = mongoose.model('Session', sessionSchema);

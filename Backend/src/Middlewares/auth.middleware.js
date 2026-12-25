const jwt = require("jsonwebtoken");

const validateSendOTP = (req, res, next) => {
  try {
    const { email } = req.body;

    if (!email) {
      return res.status(400).json({
        success: false,
        message: "Email is required.",
      });
    }

    const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    if (!emailRegex.test(email)) {
      return res.status(400).json({
        success: false,
        message: "Invalid email format.",
      });
    }

    req.body.email = email.trim().toLowerCase();
    next();
  } catch (error) {
    return res.status(500).json({
      success: false,
      message: "Validation Error",
    });
  }
};

const validateRegisterUser = (req, res, next) => {
  try {
    const { fullName, email, password, age, gender, weight, otp } = req.body;

    if (
      !fullName ||
      !email ||
      !password ||
      age === undefined ||
      !gender ||
      weight === undefined ||
      !otp
    ) {
      return res.status(400).json({
        success: false,
        message: "Please fill all fields including OTP.",
      });
    }

    if (String(otp).trim().length !== 6) {
      return res.status(400).json({
        success: false,
        message: "OTP must be a 6-digit code.",
      });
    }

    const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    if (!emailRegex.test(email)) {
      return res.status(400).json({
        success: false,
        message: "Invalid email format.",
      });
    }

    if (typeof password !== "string" || password.length < 8) {
      return res.status(400).json({
        success: false,
        message: "Password must be at least 8 characters long.",
      });
    }

    if (password.length > 72) {
      return res.status(400).json({
        success: false,
        message: "Password must be at most 72 characters long.",
      });
    }

    const normalizedGender = String(gender).trim().toUpperCase();
    if (!["MALE", "FEMALE", "OTHER"].includes(normalizedGender)) {
      return res.status(400).json({
        success: false,
        message: "Gender must be Male, Female, or Other.",
      });
    }

    const numericAge = Number(age);
    const numericWeight = Number(weight);
    if (
      !Number.isFinite(numericAge) ||
      numericAge <= 0 ||
      !Number.isFinite(numericWeight) ||
      numericWeight <= 0
    ) {
      return res.status(400).json({
        success: false,
        message: "Age and weight must be positive numbers.",
      });
    }

    req.body.gender = normalizedGender;
    req.body.age = numericAge;
    req.body.weight = numericWeight;

    next();
  } catch (error) {
    console.error("REGISTER VALIDATION ERROR:", error);
    return res.status(500).json({
      success: false,
      message: "Validation Error",
    });
  }
};

const validateLoginUser = (req, res, next) => {
  try {
    const { email, password } = req.body;

    if (!email || !password) {
      return res.status(400).json({
        success: false,
        message: "Email and password are required.",
      });
    }

    const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    if (!emailRegex.test(email)) {
      return res.status(400).json({
        success: false,
        message: "Invalid email format.",
      });
    }

    next();
  } catch (error) {
    return res.status(500).json({
      success: false,
      message: "Validation Error",
    });
  }
};

const { prisma } = require("../data/db");

/**
 * The auth token may arrive as the httpOnly cookie (browser) or as a Bearer
 * header (server-to-server, e.g. the voice agent). Both are the same signed
 * SIFRA JWT and are validated identically below.
 */
const extractAuthToken = (req) => {
  if (req.cookies?.token) return req.cookies.token;
  const header = req.headers?.authorization;
  if (typeof header === "string" && header.startsWith("Bearer ")) {
    const token = header.slice(7).trim();
    return token || null;
  }
  return null;
};

const protectRoute = async (req, res, next) => {
  try {
    const token = extractAuthToken(req);

    if (!token) {
      return res.status(401).json({
        success: false,
        message: "Not authenticated",
      });
    }

    // Only HS256 is ever minted by this backend (app + agent tokens); pin
    // the algorithm so a token can never downgrade to `none` or an
    // asymmetric algorithm. A missing secret throws here and is caught
    // below as a 401 (fail closed).
    const decoded = jwt.verify(token, process.env.JWT_SECRET, {
      algorithms: ["HS256"],
    });

    const user = await prisma.user.findUnique({
      where: { id: decoded.id },
      select: { id: true, tokenVersion: true },
    });

    if (!user) {
      return res.status(401).json({
        success: false,
        message: "Invalid or expired token",
      });
    }

    const tokenVersion = decoded.tv === undefined ? 0 : decoded.tv;
    if (tokenVersion !== (user.tokenVersion ?? 0)) {
      return res.status(401).json({
        success: false,
        message: "Session invalidated. Please log in again.",
      });
    }

    // Least privilege for voice-agent tokens: they exist only so the MCP
    // bridge can read this user's workout data. They cannot mutate workouts
    // or reach profile/auth routes.
    if (decoded.scope === "voice_agent") {
      const fullPath =
        `${req.baseUrl || ""}${req.path || ""}`.replace(/\/+$/, "") || "/";
      const readOnly = req.method === "GET" || req.method === "HEAD";
      const allowed =
        readOnly &&
        (fullPath === "/api/workouts" ||
          fullPath === "/api/workouts/stats" ||
          /^\/api\/workouts\/[^/]+$/.test(fullPath));
      if (!allowed) {
        return res.status(403).json({
          success: false,
          message: "Voice agent token is limited to read-only workout access.",
        });
      }
    }

    req.user = decoded;
    next();
  } catch (error) {
    return res.status(401).json({
      success: false,
      message: "Invalid or expired token",
    });
  }
};

module.exports = {
  validateSendOTP,
  validateRegisterUser,
  validateLoginUser,
  protectRoute,
  extractAuthToken,
};

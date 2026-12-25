/* eslint-disable react-refresh/only-export-components */

import {
  createContext,
  useContext,
  useEffect,
  useState,
  useCallback,
  useRef,
} from "react";
import { useNavigate } from "react-router-dom";

import api, { isSessionProbeRequest } from "../api/axios";

const AuthContext = createContext();

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();
  const redirectingRef = useRef(false);

  // ==========================================
  // LOGIN
  // ==========================================

  const login = (userData) => {
    redirectingRef.current = false;
    setUser(userData);
  };

  // ==========================================
  // UPDATE USER
  // ==========================================

  const updateUser = useCallback((updatedUser) => {
    setUser(updatedUser);
  }, []);

  // ==========================================
  // LOGOUT
  // ==========================================

  const logout = async () => {
    try {
      await api.post("/api/auth/logout");
    } catch (error) {
      console.error("LOGOUT ERROR:", error);
    } finally {
      redirectingRef.current = false;
      setUser(null);
    }
  };

  // ==========================================
  // CHECK SESSION
  // ==========================================

  useEffect(() => {
    const fetchUser = async () => {
      try {
        const response = await api.get("/api/auth/me");

        if (response.data.success) {
          setUser(response.data.user);
        }
      } catch (error) {
        if (error.response?.status !== 401) {
          console.error(
            "AUTH SESSION CHECK ERROR:",
            error
          );
        }

        setUser(null);
      } finally {
        setLoading(false);
      }
    };

    fetchUser();
  }, []);

  // ==========================================
  // 401 RESPONSE INTERCEPTOR
  // Redirect to /Login on session expiration (401 from any API call).
  // ==========================================

  useEffect(() => {
    const interceptor = api.interceptors.response.use(
      (response) => response,
      (error) => {
        // The session probe (/api/auth/me) and login attempt legitimately
        // return 401 without a session expiry; never redirect for those.
        // ProtectedRoute handles unauthenticated access to private pages.
        if (
          error.response?.status === 401 &&
          !isSessionProbeRequest(error.config?.url) &&
          !redirectingRef.current
        ) {
          redirectingRef.current = true;
          setUser(null);
          navigate("/Login", { replace: true });
        }
        return Promise.reject(error);
      }
    );
    return () => api.interceptors.response.eject(interceptor);
  }, [navigate]);

  // ==========================================
  // CONTEXT
  // ==========================================

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        login,
        logout,
        setUser,
        updateUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () =>
  useContext(AuthContext);
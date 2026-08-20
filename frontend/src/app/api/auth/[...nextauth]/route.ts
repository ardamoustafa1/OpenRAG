import NextAuth, { NextAuthOptions } from "next-auth";
import CredentialsProvider from "next-auth/providers/credentials";

const authOptions: NextAuthOptions = {
  providers: [
    CredentialsProvider({
      name: "Credentials",
      credentials: {
        email: { label: "Email", type: "email" },
        password: { label: "Password", type: "password" }
      },
      async authorize(credentials) {
        if (!credentials?.email || !credentials?.password) return null;
        
        try {
          const formData = new URLSearchParams();
          formData.append("username", credentials.email);
          formData.append("password", credentials.password);

          const backendUrl = process.env.NODE_ENV === "production" 
            ? "http://backend:8000" 
            : "http://127.0.0.1:8000";

          const res = await fetch(`${backendUrl}/api/v1/auth/login`, {
            method: "POST",
            headers: { "Content-Type": "application/x-www-form-urlencoded" },
            body: formData,
          });

          if (!res.ok) {
            console.error("Login failed", res.status);
            return null;
          }

          const data = await res.json();
          // Assume minimal JWT structure or a standard token return
          return {
            id: credentials.email, 
            name: credentials.email.split('@')[0], 
            email: credentials.email, 
            role: "tenant_admin", // Defaulting, you'd parse JWT in real app
            token: data.access_token 
          };
        } catch (error) {
          console.error("Auth error", error);
          return null;
        }
      }
    }),
    // OIDC / SAML providers would go here (e.g. AzureADProvider)
  ],
  callbacks: {
    async jwt({ token, user }) {
      if (user) {
        const u = user as { role?: unknown; token?: unknown };
        token.role = u.role;
        token.accessToken = u.token;
      }
      return token;
    },
    async session({ session, token }) {
      if (session.user) {
        const su = session.user as { role?: unknown };
        su.role = token.role;
        Object.assign(session, { accessToken: token.accessToken });
      }
      return session;
    }
  },
  pages: {
    signIn: "/login",
  },
  session: {
    strategy: "jwt",
    maxAge: 15 * 60, // 15 minutes to match backend
  }
};

const handler = NextAuth(authOptions);

export { handler as GET, handler as POST };

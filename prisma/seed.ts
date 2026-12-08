import { PrismaClient } from "@prisma/client";
import bcrypt from "bcryptjs";

const prisma = new PrismaClient();

async function main() {
  const email = (process.env.BOOTSTRAP_ADMIN_EMAIL ?? "admin@example.com").toLowerCase();
  const password = process.env.BOOTSTRAP_ADMIN_PASSWORD;

  if (!password || password.length < 12) {
    throw new Error("Set BOOTSTRAP_ADMIN_PASSWORD to a password of at least 12 characters.");
  }

  await prisma.user.upsert({
    where: { email },
    update: {},
    create: {
      name: "System Admin",
      email,
      passwordHash: await bcrypt.hash(password, 12),
      role: "ADMIN",
    },
  });
  await prisma.billingSettings.upsert({
    where: { id: 1 },
    update: {},
    create: { id: 1, businessName: "UBS Billing" },
  });
}

main()
  .catch((error) => {
    console.error(error);
    process.exitCode = 1;
  })
  .finally(async () => prisma.$disconnect());

import { prisma } from '../lib/prisma';
import { NotFoundError, ConflictError } from '../lib/errors';
import { AuditService } from './auditService';
import { Role } from '@prisma/client';
import crypto from 'crypto';

function generateInviteCode(prefix = 'CLN'): string {
  return `${prefix}${crypto.randomBytes(3).toString('hex').toUpperCase()}`.slice(0, 10);
}

export class ClinicService {
  static async listClinics() {
    return await prisma.clinic.findMany({
      where: { isActive: true },
      orderBy: { createdAt: 'asc' },
      select: {
        id: true,
        name: true,
        address: true,
        phone: true,
        timezone: true
      }
    });
  }

  static async createClinic(
    input: {
      name: string;
      address: string;
      phone: string;
      email?: string;
      inviteCode?: string;
      workingHours?: any;
    },
    actorId: string,
    requestId?: string
  ) {
    const code = (input.inviteCode || generateInviteCode()).trim().toUpperCase();
    const existingCode = await prisma.inviteCode.findUnique({ where: { code } });
    if (existingCode) {
      throw new ConflictError(`Invite code '${code}' is already in use.`, 'INVITE_CODE_EXISTS');
    }

    const expiresAt = new Date();
    expiresAt.setDate(expiresAt.getDate() + 365);

    return await prisma.$transaction(async (tx) => {
      const clinic = await tx.clinic.create({
        data: {
          name: input.name,
          address: input.address,
          phone: input.phone,
          email: input.email || null,
          timezone: 'Asia/Kolkata',
          workingHours: input.workingHours || {
            monday: { open: '09:00', close: '18:00' },
            tuesday: { open: '09:00', close: '18:00' },
            wednesday: { open: '09:00', close: '18:00' },
            thursday: { open: '09:00', close: '18:00' },
            friday: { open: '09:00', close: '18:00' },
            saturday: { open: '09:00', close: '18:00' },
            sunday: { closed: true }
          },
          isActive: true
        }
      });

      const invite = await tx.inviteCode.create({
        data: {
          clinicId: clinic.id,
          code,
          role: Role.MANAGER,
          expiresAt
        }
      });

      await AuditService.log(
        {
          clinicId: clinic.id,
          actorType: 'SERVICE',
          actorId,
          action: 'CREATE_CLINIC',
          entity: 'Clinic',
          entityId: clinic.id,
          afterJson: { name: clinic.name, inviteCode: invite.code },
          requestId
        },
        tx
      );

      return {
        clinic,
        inviteCode: invite.code,
        deepLinkCommand: `/start clinic_${clinic.id}`
      };
    });
  }

  static async getProfile(clinicId: string) {
    const clinic = await prisma.clinic.findUnique({
      where: { id: clinicId }
    });

    if (!clinic) {
      throw new NotFoundError(`Clinic not found with ID ${clinicId}`, 'CLINIC_NOT_FOUND');
    }

    return clinic;
  }

  static async updateProfile(
    clinicId: string,
    updates: { name?: string; address?: string; phone?: string; workingHours?: any },
    actorId: string,
    requestId?: string
  ) {
    const existing = await prisma.clinic.findUnique({
      where: { id: clinicId }
    });

    if (!existing) {
      throw new NotFoundError(`Clinic not found with ID ${clinicId}`, 'CLINIC_NOT_FOUND');
    }

    const updated = await prisma.clinic.update({
      where: { id: clinicId },
      data: updates
    });

    await AuditService.log({
      clinicId,
      actorType: 'MANAGER',
      actorId,
      action: 'UPDATE_CLINIC_PROFILE',
      entity: 'Clinic',
      entityId: clinicId,
      beforeJson: existing,
      afterJson: updated,
      requestId
    });

    return updated;
  }
}


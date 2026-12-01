import { prisma } from '../lib/prisma';
import { EscalationStatus } from '@prisma/client';
import { ForbiddenError, NotFoundError } from '../lib/errors';
import { logger } from '../lib/logger';
import { AuditService } from './auditService';

export interface CreateEscalationDTO {
  clinicId: string;
  userId?: string;
  patientName?: string;
  patientPhone?: string;
  reason: string;
  summary: string;
  requestId?: string;
}

export class EscalationService {
  static async createEscalation(dto: CreateEscalationDTO) {
    const escalation = await prisma.escalation.create({
      data: {
        clinicId: dto.clinicId,
        userId: dto.userId || null,
        patientName: dto.patientName || null,
        patientPhone: dto.patientPhone || null,
        reason: dto.reason,
        summary: dto.summary,
        status: EscalationStatus.OPEN
      }
    });

    logger.warn(`🚨 Escalation created [${escalation.reason}]: ${escalation.summary}`, {
      escalationId: escalation.id,
      clinicId: escalation.clinicId,
      patientPhone: escalation.patientPhone ? '[REDACTED]' : undefined
    });

    await AuditService.log({
      clinicId: dto.clinicId,
      actorType: 'SERVICE',
      actorId: dto.userId || 'SYSTEM',
      action: 'CREATE_ESCALATION',
      entity: 'Escalation',
      entityId: escalation.id,
      afterJson: { reason: escalation.reason, summary: escalation.summary },
      requestId: dto.requestId
    });

    // Include linked managers/staff Telegram IDs so the Telegram agent can notify clinic staff
    const staffRecipients = await prisma.user.findMany({
      where: {
        clinicId: dto.clinicId,
        role: { in: ['MANAGER', 'STAFF'] }
      },
      select: { telegramId: true }
    });

    return {
      ...escalation,
      notifyTelegramIds: staffRecipients.map((u) => u.telegramId)
    };
  }

  static async listEscalations(clinicId: string, status?: EscalationStatus) {
    return await prisma.escalation.findMany({
      where: {
        clinicId,
        ...(status ? { status } : {})
      },
      orderBy: { createdAt: 'desc' }
    });
  }

  static async resolveEscalation(id: string, actorId: string, actorClinicId?: string | null, requestId?: string) {
    const existing = await prisma.escalation.findUnique({ where: { id } });
    if (!existing) {
      throw new NotFoundError(`Escalation not found with ID ${id}`, 'ESCALATION_NOT_FOUND');
    }
    if (actorClinicId && existing.clinicId !== actorClinicId) {
      throw new ForbiddenError('Access denied: Cannot resolve escalation of another clinic', 'CROSS_CLINIC_DENIED');
    }

    const updated = await prisma.escalation.update({
      where: { id },
      data: { status: EscalationStatus.RESOLVED }
    });

    await AuditService.log({
      clinicId: existing.clinicId,
      actorType: 'MANAGER',
      actorId,
      action: 'RESOLVE_ESCALATION',
      entity: 'Escalation',
      entityId: id,
      beforeJson: { status: existing.status },
      afterJson: { status: updated.status },
      requestId
    });

    return updated;
  }
}


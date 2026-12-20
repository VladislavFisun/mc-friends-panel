package fkae;

import java.lang.instrument.ClassFileTransformer;
import java.lang.instrument.Instrumentation;
import java.security.ProtectionDomain;
import org.objectweb.asm.ClassReader;
import org.objectweb.asm.ClassWriter;
import org.objectweb.asm.Opcodes;
import org.objectweb.asm.tree.*;

/** Restore read interest after Forge switches from handshake to login on Netty's event loop. */
public final class ForgeRead implements ClassFileTransformer, Opcodes {
    public static void premain(String args, Instrumentation instrumentation) {
        instrumentation.addTransformer(new ForgeRead());
    }

    @Override
    public byte[] transform(ClassLoader loader, String name, Class<?> type,
                            ProtectionDomain domain, byte[] bytes) {
        if (!"net/minecraft/network/Connection".equals(name)) return null;
        var reader = new ClassReader(bytes);
        var node = new ClassNode();
        reader.accept(node, 0);
        for (var method : node.methods) {
            if (!method.name.startsWith("lambda$setProtocol$") || !method.desc.equals("()V")
                    || (method.access & ACC_STATIC) != 0) continue;
            for (var insn : method.instructions) {
                if (!(insn instanceof MethodInsnNode call)
                        || !call.owner.equals("io/netty/channel/ChannelConfig")
                        || !call.name.equals("setAutoRead")
                        || !call.desc.equals("(Z)Lio/netty/channel/ChannelConfig;")
                        || call.getPrevious().getOpcode() != ICONST_1
                        || call.getNext().getOpcode() != POP) continue;
                var config = call.getPrevious().getPrevious();
                if (!(config instanceof MethodInsnNode get) || !get.name.equals("config")
                        || !(get.getPrevious() instanceof FieldInsnNode field)
                        || !field.owner.equals(name) || field.getOpcode() != GETFIELD
                        || !field.desc.equals("Lio/netty/channel/Channel;")) continue;
                // A queued clearReadPending can run after autoRead has already become true.
                // The next setAutoRead(true) is then a no-op. read() re-arms OP_READ.
                var read = new InsnList();
                read.add(new VarInsnNode(ALOAD, 0));
                read.add(new FieldInsnNode(GETFIELD, name, field.name, field.desc));
                read.add(new MethodInsnNode(INVOKEINTERFACE, "io/netty/channel/Channel",
                                            "read", "()Lio/netty/channel/Channel;", true));
                read.add(new InsnNode(POP));
                method.instructions.insert(call.getNext(), read);
                var writer = new ClassWriter(reader, 0);
                node.accept(writer);
                System.out.println("[FKAE] Forge protocol read adapter loaded");
                return writer.toByteArray();
            }
        }
        System.err.println("[FKAE] Unrecognized Forge protocol handler, skipped");
        return null;
    }
}

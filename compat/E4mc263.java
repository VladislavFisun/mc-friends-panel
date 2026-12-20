package fkae;

import java.lang.classfile.ClassFile;
import java.lang.classfile.ClassTransform;
import java.lang.classfile.CodeModel;
import java.lang.constant.ClassDesc;
import java.lang.constant.MethodTypeDesc;
import java.lang.instrument.ClassFileTransformer;
import java.lang.instrument.Instrumentation;
import java.security.ProtectionDomain;

import static java.lang.constant.ConstantDescs.CD_boolean;

/** Dedicated servers only. Minecraft 26.3 uses PermissionCheck instead of integer levels. */
public final class E4mc263 implements ClassFileTransformer {
    public static void premain(String args, Instrumentation instrumentation) {
        instrumentation.addTransformer(new E4mc263());
    }

    @Override
    public byte[] transform(ClassLoader loader, String name, Class<?> type,
                            ProtectionDomain domain, byte[] bytes) {
        if (!"link/e4mc/E4mcClient".equals(name)) return null;
        var source = ClassDesc.of("net.minecraft.commands.CommandSourceStack");
        var commands = ClassDesc.of("net.minecraft.commands.Commands");
        var check = ClassDesc.of("net.minecraft.server.permissions.PermissionCheck");
        var permissions = ClassDesc.of("net.minecraft.server.permissions.PermissionSet");
        var signature = MethodTypeDesc.of(CD_boolean, source);
        var cf = ClassFile.of();
        var model = cf.parse(bytes);
        var predicate = model.methods().stream()
            .filter(m -> m.methodName().equalsString("lambda$registerCommands$0")
                      && m.methodTypeSymbol().equals(signature) && m.flags().has(java.lang.reflect.AccessFlag.STATIC))
            .findFirst().orElseThrow();
        // Equivalent to Commands.LEVEL_OWNERS.check(source.permissions()).
        // Never allow an ordinary player to run the relay management commands.
        byte[] result = cf.transformClass(model, ClassTransform.transformingMethods(
            m -> m == predicate, (mb, element) -> {
                if (!(element instanceof CodeModel)) {
                    mb.with(element);
                    return;
                }
                mb.withCode(code -> code
                .getstatic(commands, "LEVEL_OWNERS", check)
                .aload(0)
                .invokevirtual(source, "permissions", MethodTypeDesc.of(permissions))
                .invokeinterface(check, "check", MethodTypeDesc.of(CD_boolean, permissions))
                .ireturn());
            }));
        System.out.println("[FKAE] e4mc 26.3 owner permission adapter loaded");
        return result;
    }
}
